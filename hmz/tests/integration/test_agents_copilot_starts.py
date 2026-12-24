"""Copilot session boundaries, cold-start contention, and GitHub backoff."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor.agents import AcpAgent, AcpAgentConfig, Failed, Unrecoverable
from hmz.coganchor.agents import copilot as limits
from tests.integration.doubles_agents import standins

if TYPE_CHECKING:
    from pathlib import Path

    from tests.integration.doubles_agents import Standins

_CLI = r"""
note()
old = ""
for line in sys.stdin:
    request = json.loads(line)
    method, params, at = request["method"], request["params"], request["id"]
    note(method)
    response = {"jsonrpc": "2.0", "id": at}
    result = {}
    if method == "initialize":
        result = {"protocolVersion": 1, "agentInfo": {"name":"Copilot"},
                  "agentCapabilities":{"sessionCapabilities":{"close":{}}}}
    if method == "session/new":
        if "once" in argv and not LOG.with_suffix(".once").exists():
            LOG.with_suffix(".once").touch()
            response["error"] = {"code":-32000, "message":"Authentication required"}
        if "retry-after" in argv and not LOG.with_suffix(".once").exists():
            LOG.with_suffix(".once").touch()
            response["error"] = {"code":-32001,
                "message":"GitHub API rate limit exceeded. Retry-After: 75"}
        if "throttle" in argv:
            print("Failed to fetch PAT user login (403): GitHub returned: "
                  "API rate limit exceeded for user ID 123. secret", file=sys.stderr)
            sys.exit(7)
        if "auth" in argv:
            response["error"] = {"code":-32000,"message":"Authentication required"}
        if "deny" in argv:
            response["error"] = {"code":-32001,"message":"403 permission denied"}
        current = f"{os.getpid()}-{at}"
        result = {"sessionId":current}
    if method == "session/close":
        old = params["sessionId"]
        if "refuse-close" in argv:
            response["error"] = {"code":-32601, "message":"unsupported"}
    if method == "session/prompt":
        assert current == params["sessionId"]
        if "limited" in argv:
            response["error"] = {"code": -32001, "message":"GitHub API rate limit exceeded. "
                                 "Retry-After: 90 secret"}
        for sid in (old,current):
            if sid:
                out({"jsonrpc":"2.0","method":"session/update",
                     "params":{"sessionId":sid,"update":{"sessionUpdate":"agent_message_chunk",
                     "content":{"type":"text","text":sid}}}})
        result = {"stopReason":"end_turn"}
    if "error" not in response:
        response["result"] = result
    out(response)
"""


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    scripts = standins(tmp_path, monkeypatch)
    scripts.install("copilot", _CLI)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "token-for-fixture")
    return scripts


def _agent(mode: str = "") -> AcpAgent:
    return AcpAgent(
        AcpAgentConfig(
            cli="copilot-rsi", command=("copilot", "--acp", mode), model="m", effort="e"
        )
    )


def _one(agent: AcpAgent, directory: Path) -> str:
    session = agent.new(directory)
    try:
        answer = session("hello")
        assert answer == session.id
        return answer
    finally:
        session.close()


def test_reuse_only_a_closed_session_in_the_same_scope(
    tmp_path: Path,
    cli: Standins,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent = _agent()
    monkeypatch.setattr(limits, "_GAP", 0)
    try:
        first = _one(agent, tmp_path)
        second = _one(agent, tmp_path)
        assert first != second
        assert cli.said().count("initialize") == 1
        assert cli.said().count("session/new") == 2
        assert cli.said().count("session/close") == 2
        _one(agent, tmp_path / "home")
        monkeypatch.setenv("HMZ_DEVICE_TOKEN", "new-job")
        _one(agent, tmp_path / "home")
        monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "new-user")
        _one(agent, tmp_path / "home")
        assert cli.said().count("initialize") == 4
    finally:
        agent.stop()


def test_a_refused_close_discards_the_process(
    tmp_path: Path,
    cli: Standins,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent = _agent("refuse-close")
    monkeypatch.setattr(limits, "_GAP", 0)
    try:
        assert _one(agent, tmp_path) != _one(agent, tmp_path)
        assert cli.said().count("initialize") == 2
    finally:
        agent.stop()


@pytest.mark.parametrize("mode", ["auth", "throttle", "limited"])
def test_waits_can_be_cancelled_and_prompts_are_never_replayed(
    tmp_path: Path,
    cli: Standins,
    mode: str,
) -> None:
    agent = _agent(mode)
    try:
        gate = limits.CopilotStarts(os.environ, "default")
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                waiting = pool.submit(_one, agent, tmp_path)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if (
                        gate.path.exists()
                        and json.loads(gate.path.read_text())["pause"]
                    ):
                        break
                    time.sleep(0.02)
                assert "token-for-fixture" not in str(gate.path) + gate.path.read_text()
                waited = json.loads(gate.path.read_text())["pause"] - time.time()
                assert waited == pytest.approx(90 if mode == "limited" else 60, abs=3)
                if mode == "limited":
                    with pytest.raises(Unrecoverable) as failed:
                        waiting.result(timeout=3)
                    assert "paused for" in failed.value.stderr
                    assert "secret" not in failed.value.stderr
                    assert cli.said().count("session/prompt") == 1
                else:
                    assert not waiting.done()
                    assert "session/prompt" not in cli.said()
            finally:
                agent.stop()
            assert waiting.exception(timeout=3) is not None
        assert cli.said().count("initialize") == 1
    finally:
        agent.stop()


@pytest.mark.parametrize(
    ("mode", "attempts", "seconds"),
    [("once", 2, 60), ("retry-after", 2, 75), ("auth", 3, 180), ("throttle", 3, 180)],
)
def test_only_the_pre_prompt_handshake_retries(
    tmp_path: Path,
    cli: Standins,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    attempts: int,
    seconds: int,
) -> None:
    agent = _agent(mode)
    session = agent.new(tmp_path)
    now = 1_800_000_000.0
    monkeypatch.setattr(limits, "time", SimpleNamespace(time=lambda: now))

    def advance(delay: float) -> bool:
        nonlocal now
        now += delay
        return False

    monkeypatch.setattr(session, "_sits", advance)
    try:
        if mode in {"auth", "throttle"}:
            with pytest.raises(Unrecoverable) as failed:
                session("hello")
            assert "secret" not in failed.value.stderr
            assert "session/prompt" not in cli.said()
        else:
            assert session("hello") == session.id
            assert cli.said().count("session/prompt") == 1
            gate = limits.CopilotStarts(os.environ, "default")
            assert not json.loads(gate.path.read_text())["pause"]
        assert cli.said().count("initialize") == attempts
        assert now - 1_800_000_000 == seconds
    finally:
        session.close()
        agent.stop()


def test_permission_denial_does_not_trigger_backoff(
    tmp_path: Path, cli: Standins
) -> None:
    agent = _agent("deny")
    try:
        with pytest.raises(Failed, match="403 permission denied"):
            _one(agent, tmp_path)
        gate = limits.CopilotStarts(os.environ, "default")
        assert not json.loads(gate.path.read_text())["pause"]
    finally:
        agent.stop()


def test_parallel_runners_share_a_single_cold_probe(
    tmp_path: Path, cli: Standins
) -> None:
    worker = """
from hmz.coganchor.agents import AcpAgent, AcpAgentConfig, Unrecoverable
agent = AcpAgent(AcpAgentConfig(cli="copilot-rsi", command=("copilot","--acp","auth"),
                               model="m", effort="e"))
import threading
timer = threading.Timer(2, agent.stop)
timer.start()
try:
    agent.new()("hello")
except Unrecoverable:
    print("refused")
except Exception:
    if not agent.stopped:
        raise
    print("cancelled")
finally:
    timer.cancel()
    agent.stop()
"""

    def run(_: int) -> str:
        return subprocess.run(
            [sys.executable, "-c", worker],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            check=True,
            timeout=12,
        ).stdout

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(4)))
    assert all("refused" in r or "cancelled" in r for r in results)
    assert cli.said().count("initialize") == 1


def test_reset_probe_and_rolling_budget(
    cli: Standins,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del cli
    now = 1_800_000_000.0
    monkeypatch.setattr(limits, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(limits, "_HOURLY", 2)
    gate = limits.CopilotStarts(os.environ, "runner")
    peer = limits.CopilotStarts(os.environ, "review")
    other = limits.CopilotStarts({"GH_TOKEN": "another-fixture"}, "runner")

    def blocked(seconds: float) -> bool:
        assert seconds > 0
        return True

    def idle(seconds: float) -> bool:
        pytest.fail(f"unexpected wait of {seconds} seconds")

    def notice(_: str) -> None:
        pass

    reset = datetime.fromtimestamp(now + 300, UTC).isoformat()
    gate.observe(f"GitHub API rate limit exceeded. Rate limit resets at {reset}.")
    with other.opening(idle, notice):
        pass
    now += 299
    with pytest.raises(InterruptedError), peer.opening(blocked, notice):
        pytest.fail("a different role cannot bypass the credential's cooldown")
    now += 1
    with peer.opening(idle, notice):
        now += 3
        with pytest.raises(InterruptedError), gate.opening(blocked, notice):
            pytest.fail("a single recovery probe must finish first")
    with gate.opening(idle, notice):
        pass
    now += 3
    with pytest.raises(InterruptedError), peer.opening(blocked, notice):
        pytest.fail("too many cold starts")
    now += 3600
    with peer.opening(idle, notice):
        pass


def test_late_limit_extends_a_pause_and_survives_an_older_probe(cli: Standins) -> None:
    del cli
    gate = limits.CopilotStarts(os.environ, "runner")
    with gate.opening(lambda _: False, lambda _: None):
        retry = int(time.time()) + 600
        gate.observe(
            json.dumps({"x-ratelimit-remaining": "0", "x-ratelimit-reset": retry})
        )
        gate.observe("GitHub API rate limit exceeded. Retry-After: 1")
    assert json.loads(gate.path.read_text())["pause"] == retry


def _user_response(login: str, *, age: int = 0) -> bytes:
    response = {
        "schemaVersion": 1,
        "retrievedAt": datetime.fromtimestamp(time.time() - age, UTC).isoformat(),
        "generation": "generation",
        "response": {"login": login},
    }
    return (
        b"// Disposable cache\n"
        + json.dumps({"copilotUserCache": {"v1:" + "a" * 64: response}}).encode()
    )


def test_workers_copy_one_response_without_sharing_scratch(
    tmp_path: Path,
    cli: Standins,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del cli
    monkeypatch.setattr(limits, "_GAP", 0)
    env = {"COPILOT_GITHUB_TOKEN": "fixture-credential"}

    def start(
        label: str, account: str = "a", **extra: str
    ) -> tuple[limits.CopilotStarts, Path]:
        scratch = tmp_path / label
        scratch.mkdir()
        gate = limits.CopilotStarts(env | extra, account, str(scratch))
        with gate.opening(lambda _: False, lambda _: None):
            pass
        return gate, scratch / "cache/xdg_cache_home/copilot/copilot-user-cache.json"

    first, original = start("one")
    raw = _user_response("one")
    original.write_bytes(raw)
    original.with_name("settings.json").write_text("private")
    first.publish(env)
    assert first.identity
    assert first.identity.path.stat().st_mode & 0o777 == 0o600
    original.write_bytes(_user_response("modified during the prompt"))
    _, copied = start("two")
    assert copied.read_bytes() == raw
    assert not copied.samefile(original)
    assert list(copied.parent.iterdir()) == [copied]
    assert not start("third", account="b")[1].exists()
    assert not start("fourth", COPILOT_GH_HOST="enterprise.example")[1].exists()
    assert not start("fifth", COPILOT_GITHUB_TOKEN="different")[1].exists()
    assert not start("override", COPILOT_CACHE_HOME="/explicit")[1].exists()
    first.observe("authentication required", auth_error=True)
    assert not first.identity.path.exists()
    assert not original.exists()
    assert copied.read_bytes() == raw


@pytest.mark.parametrize(
    "kind", ["stale", "token", "symlink", "hardlink", "malformed", "existing"]
)
def test_unsafe_identity_files_are_never_exported(
    cli: Standins, tmp_path: Path, kind: str
) -> None:
    del cli
    env = {"GH_TOKEN": "fixture-credential"}
    gate = limits.CopilotStarts(env, "one", str(tmp_path))
    assert gate.identity
    local = tmp_path / "cache/xdg_cache_home/copilot/copilot-user-cache.json"
    private = tmp_path / "private"
    private.write_bytes(_user_response("private"))
    if kind == "existing":
        local.parent.mkdir(parents=True)
        local.write_bytes(private.read_bytes())
    with gate.opening(lambda _: False, lambda _: None):
        if kind == "symlink":
            local.symlink_to(private)
        elif kind == "hardlink":
            local.hardlink_to(private)
        elif kind == "malformed":
            local.write_bytes(b"{")
        elif kind == "stale":
            local.write_bytes(_user_response("expired", age=1200))
        elif kind == "token":
            local.write_bytes(_user_response(env["GH_TOKEN"]))
        gate.publish(env)
    assert not gate.identity.path.exists()


def test_expired_identity_allows_one_refresher_in_a_busy_window(
    cli: Standins,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del cli
    monkeypatch.setattr(limits, "_GAP", 0)
    env = {"GH_TOKEN": "shared-credential"}
    with limits.CopilotStarts(env, "one").opening(lambda _: False, lambda _: None):
        pass
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    first = limits.CopilotStarts(env, "one", str(tmp_path / "a"))
    peer = limits.CopilotStarts(env, "one", str(tmp_path / "b"))
    assert first.identity
    first.identity.path.write_bytes(_user_response("expired", age=1200))
    with first.opening(lambda _: False, lambda _: None):
        assert not first.identity.path.exists()
        with (
            pytest.raises(InterruptedError),
            peer.opening(lambda _: True, lambda _: None),
        ):
            pytest.fail("multiple identity refreshes")
        local = tmp_path / "a/cache/xdg_cache_home/copilot/copilot-user-cache.json"
        local.write_bytes(_user_response("current"))
        first.publish(env)
    with peer.opening(lambda _: True, lambda _: None):
        copied = tmp_path / "b/cache/xdg_cache_home/copilot/copilot-user-cache.json"
        assert copied.read_bytes() == local.read_bytes()
