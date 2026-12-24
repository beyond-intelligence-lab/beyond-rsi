"""Coordinate Copilot ACP cold starts across independent local flow runners."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import stat
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from hmz import atomic, places

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from pathlib import Path

# Local launch budget, in processes (GitHub counts HTTP requests). Allow parallel
# turns, but stagger fresh CLIs and reserve headroom for other GitHub clients.
_HOURLY = 240
_GAP = 2.0
_PROBE = 90.0
_IDENTITY = "copilot-user-cache.json"
_MAX_BYTES = 256 * 1024
_MAX_AGE = 600
_LIMIT = re.compile(
    r"(?:github(?: returned:)? |failed to fetch PAT user login \((?:403|429)\).*?)"
    r"(?:secondary )?api rate limit exceeded|api rate limit exceeded for user id"
    r"|github.*?secondary rate limit|x-ratelimit-remaining[\"':\s=]+0\b",
    re.IGNORECASE,
)
_RESET = re.compile(r"rate limit resets at ([\d:.+TZ-]+)", re.IGNORECASE)
_EPOCH = re.compile(r"x-ratelimit-reset[\"':\s=]+(\d{9,11})\b", re.IGNORECASE)
_RETRY = re.compile(r"retry-after[\"':\s=]+(\d{1,7})\b", re.IGNORECASE)


@dataclass
class _Window:
    starts: list[float] = field(default_factory=list[float])
    pause: float = 0.0
    probe: float = 0.0
    failures: int = 0


@contextlib.contextmanager
def _cache_dir(scratch: str) -> Generator[int]:
    """Follow the local fence's XDG cache redirection, never a worker's symlinks."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    with contextlib.ExitStack() as stack:
        parent = os.open(scratch, flags)
        stack.callback(os.close, parent)
        for folder in ("cache", "xdg_cache_home", "copilot"):
            with contextlib.suppress(FileExistsError):
                os.mkdir(folder, mode=0o700, dir_fd=parent)
            parent = os.open(folder, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


def _response(raw: bytes) -> float:
    """Accept a single native user response, preserving its own key and expiry."""
    if not raw or len(raw) > _MAX_BYTES:
        return 0.0
    try:
        payload = json.loads(
            b"\n".join(line for line in raw.splitlines() if not line.startswith(b"//"))
        )
        if list(payload) != ["copilotUserCache"]:
            return 0.0
        ((key, record),) = payload["copilotUserCache"].items()
        if not re.fullmatch(r"v1:[0-9a-f]{64}", key) or record["schemaVersion"] != 1:
            return 0.0
        if not isinstance(record["response"], dict) or not record["response"].get(
            "login"
        ):
            return 0.0
        retrieved = datetime.fromisoformat(record["retrievedAt"])
        if retrieved.tzinfo and 0 <= time.time() - retrieved.timestamp() < _MAX_AGE:
            return retrieved.timestamp()
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        pass
    return 0.0


class CopilotIdentity:
    """Give each fenced CLI its own copy. Publish only before the first prompt."""

    def __init__(self, home: Path, scratch: str, scope: str) -> None:
        self.path = home / f"copilot-{scope}.identity"
        self.scratch = scratch
        self.seeded = False
        self._version = 0.0

    def seed(self) -> None:
        """Copy a fresh response to a new sandbox, never to an existing CLI cache."""
        with contextlib.suppress(OSError), _cache_dir(self.scratch) as folder:
            # The agent owns this scratch directory. A pre-existing cache may
            # already have been modified by a previous turn. Never publish it.
            with contextlib.suppress(FileNotFoundError):
                os.stat(_IDENTITY, dir_fd=folder, follow_symlinks=False)
                return
            previous = self.path.read_bytes() if self.path.is_file() else b""
            self._version = _response(previous)
            if self._version:
                atomic.creates(_IDENTITY, previous, dir_fd=folder, mode=0o600)
            elif previous:
                self.path.unlink(missing_ok=True)
            self.seeded = True

    def invalidate(self) -> None:
        """A retry in the same sandbox must not reuse its rejected copy."""
        with contextlib.suppress(OSError):
            self.path.unlink(missing_ok=True)
        if self.seeded:
            with contextlib.suppress(OSError), _cache_dir(self.scratch) as folder:
                os.unlink(_IDENTITY, dir_fd=folder)

    @property
    def needs_refresh(self) -> bool:
        """Keep one refresher even when the cache expires inside a busy hour."""
        return self.seeded and not self._version

    def publish(self, env: Mapping[str, str]) -> None:
        if not self.seeded:
            return
        with contextlib.suppress(OSError), _cache_dir(self.scratch) as folder:
            fd = os.open(
                _IDENTITY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder
            )
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return
                raw = stream.read(_MAX_BYTES + 1)
            if any(env.get(key) and env[key].encode() in raw for key in _TOKENS):
                return
            version = _response(raw)
            if version > self._version and (
                not self.path.exists() or version > _response(self.path.read_bytes())
            ):
                atomic.writes(self.path, raw, mode=0o600)


def _deadline(message: str, now: float) -> float:
    """Use the latest explicit server deadline, including the CLI's UTC log format."""
    deadlines = [now + int(seconds) for seconds in _RETRY.findall(message)]
    deadlines.extend(float(epoch) for epoch in _EPOCH.findall(message))
    for stamp in _RESET.findall(message):
        with contextlib.suppress(ValueError, OverflowError, OSError):
            reset = datetime.fromisoformat(stamp.rstrip("."))
            if reset.tzinfo:
                deadlines.append(reset.timestamp())
    return max(deadlines, default=0.0)


_TOKENS = ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")


class CopilotStarts:
    """One credential's launch history and backoff, outside all agent worktrees."""

    def __init__(
        self, env: Mapping[str, str], account: str, scratch: str | None = None
    ) -> None:
        token = next((env[key] for key in _TOKENS if env.get(key)), "")
        identity = "token:" + token if token else "account:" + account
        digest = hashlib.sha256(identity.encode()).hexdigest()
        self.path = places.machine() / f"copilot-{digest}.json"
        self.identity: CopilotIdentity | None = None
        self.has_token = bool(token)
        if scratch and token and not env.get("COPILOT_CACHE_HOME"):
            host = env.get("COPILOT_GH_HOST") or env.get("GH_HOST") or "github.com"
            scope = hashlib.sha256(
                json.dumps([digest, account, host]).encode()
            ).hexdigest()
            self.identity = CopilotIdentity(self.path.parent, scratch, scope)
        self.account = account
        self.problem = ""
        self._until = 0.0

    @contextlib.contextmanager
    def _locked(self) -> Generator[_Window]:
        # Never hold a lock over sleep, process startup, or an ACP round trip.
        import fcntl

        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                state = _Window(**json.loads(self.path.read_bytes()))
            except FileNotFoundError:
                state = _Window()
            yield state

    def _save(self, state: _Window) -> None:
        atomic.writes(self.path, json.dumps(asdict(state)), mode=0o600)

    def _reserve(self) -> tuple[float, float]:
        """Return seconds to wait or admit one process, with a bounded probe lease."""
        with self._locked() as state:
            now = time.time()
            recent = [t for t in state.starts if now - 3600 < t <= now]
            deadline = state.pause
            if recent:
                deadline = max(deadline, recent[-1] + _GAP)
            if len(recent) >= _HOURLY:
                deadline = max(deadline, recent[0] + 3600)
            if deadline > now:
                return min(deadline - now, 30.0), 0.0
            if state.probe > now:
                return min(state.probe - now, 0.5), 0.0
            probe = 0.0
            if not recent:
                state.failures = 0
            if self.identity:
                self.identity.seed()
            if (
                state.pause
                or not recent
                or state.probe
                or (self.identity and self.identity.needs_refresh)
            ):
                probe = now + _PROBE
                state.probe = probe
            state.starts = [*recent, now]
            self._save(state)
            return 0.0, probe

    @contextlib.contextmanager
    def opening(
        self, sleep: Callable[[float], bool], notice: Callable[[str], None]
    ) -> Generator[None]:
        reported = False
        while True:
            delay, probe = self._reserve()
            if not delay:
                break
            if not reported:
                notice("Waiting for Copilot startup capacity or GitHub API reset.")
                reported = True
            if sleep(delay):
                raise InterruptedError("Copilot launch cancelled")
        succeeded = False
        try:
            yield
            succeeded = True
        finally:
            if probe:
                with self._locked() as state:
                    if state.probe == probe:
                        state.probe = 0.0
                        if succeeded:
                            state.pause = 0.0
                            state.failures = 0
                        self._save(state)

    def observe(self, message: str, *, auth_error: bool = False) -> None:
        """Only process CLI diagnostics and ACP errors, never assistant or tool output."""
        limited = _LIMIT.search(message)
        if not limited and not auth_error:
            return
        with self._locked() as state:
            if self.identity and auth_error:
                self.identity.invalidate()
            now = time.time()
            until = _deadline(message, now) if limited else 0.0
            if not self.problem:
                state.failures = min(state.failures + 1, 7)
            if until <= now:
                until = (
                    self._until
                    if self._until > now
                    else now + min(3600, 60 * 2 ** max(0, state.failures - 1))
                )
            self._until = max(until, state.pause)
            # An older successful probe must never clear a more recent refusal.
            state.probe = 0.0
            state.pause = self._until
            self._save(state)
            why = (
                "GitHub API rate limit"
                if limited
                else "Copilot authentication unavailable"
            )
            self.problem = (
                f"{why}. New Copilot starts paused for {math.ceil(self._until - now)}s."
            )

    def publish(self, env: Mapping[str, str]) -> None:
        if self.identity and not self.problem:
            with self._locked() as state:
                if state.pause <= time.time():
                    self.identity.publish(env)
