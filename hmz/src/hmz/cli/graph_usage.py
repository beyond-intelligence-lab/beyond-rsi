"""Local graph accounting. Only the daemon's registered sessions are eligible."""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz import settings

if TYPE_CHECKING:
    from collections.abc import Iterable

type Row = dict[str, Any]


def _mapping(value: object) -> Row:
    return cast("Row", value) if isinstance(value, dict) else {}


@lru_cache(maxsize=512)
def _bill(path: Path, modified: int, size: int) -> Row:
    """Cache counters, not messages. A checkpoint and shutdown cover the same calls."""
    del modified, size
    best: Row = {"billing": "unavailable"}
    with path.open("rb") as stream:
        for line in stream:
            if (
                b"session.shutdown" not in line
                and b"session.usage_checkpoint" not in line
            ):
                continue
            try:
                event = _mapping(json.loads(line))
            except ValueError:
                continue
            if event.get("type") not in (
                "session.shutdown",
                "session.usage_checkpoint",
            ):
                continue
            data = _mapping(event.get("data"))
            snapshot = _mapping(data.get("accountingSnapshot")) or data
            amount = snapshot.get("totalNanoAiu", data.get("totalNanoAiu"))
            if type(amount) is float and amount.is_integer():
                amount = int(amount)
            if type(amount) is not int or amount < best.get("nano_aiu", 0):
                continue
            complete = snapshot.get("aiCreditsStatus") == "complete"
            best = {
                "nano_aiu": amount,
                "billing": "complete" if complete else "partial",
                "billed_at": event.get("timestamp"),
            }
    return best


class Billing:
    """Read only explicitly configured local Copilot state, never a chat-supplied path."""

    def __init__(self) -> None:
        self.clis = _mapping(settings.read().get("clis"))

    def __call__(self, entry: Row) -> Row:
        backend = entry.get("backend", "")
        ident = entry.get("ident", "")
        if (
            not (backend == "copilot" or backend.startswith("copilot-"))
            or entry.get("provider", "") not in ("", "local")
            or entry.get("harness", "") not in ("", "local")
            or not re.fullmatch(r"[\w-]+", ident)
        ):
            return {}
        for directory in _mapping(self.clis.get(backend)).get("state", []):
            if not isinstance(directory, str):
                continue
            try:
                root = Path(directory).expanduser()
                if not root.is_absolute() or root.name != ".copilot":
                    continue
                root = root.resolve()
                path = root / "session-state" / ident / "events.jsonl"
                if path.resolve(strict=True) != path or not path.is_file():
                    continue
                stat = path.stat()
                return _bill(path, stat.st_mtime_ns, stat.st_size)
            except (OSError, RuntimeError, ValueError):
                continue
        return {"billing": "unavailable"}


def _stamp(value: str | None) -> float:
    try:
        return datetime.fromisoformat(value or "").timestamp()
    except (OSError, ValueError, OverflowError):
        return 0


class Ledger:
    """Index chat ownership without counting a reused planner chat once per turn."""

    def __init__(self, console: dict[str, str], events: Iterable[Row]) -> None:
        self.refs = console.copy()
        self.roles = {key: key.partition(":")[0] for key in console}
        self.visits: dict[str, str] = {}
        self.runs: dict[str, str] = {}
        self.windows: dict[str, tuple[float, float]] = {}
        self.plans: dict[str, set[str]] = {}
        run = ""
        for event in events:
            kind, data = event["kind"], event["data"]
            if kind == "explore":
                run = data["run"]
                self.windows[run] = (event["at"], float("inf"))
            elif kind == "ended" and run:
                self.windows[run] = (self.windows[run][0], event["at"])
                run = ""
            elif kind == "started":
                job = data["job"]
                self.roles[job] = data["role"]
                self.visits[job] = data["visit"]
                if run and data.get("assignment"):
                    self.runs[job] = run
            elif kind == "chat":
                self.refs[data["job"]] = data["chat"]
            elif kind == "plan" and data.get("chat"):
                key = "B:" + data["chat"]
                self.refs[key] = data["chat"]
                self.roles[key] = "B"
                self.plans.setdefault(key, set()).add(run)
            elif data.get("decision_chat"):
                key = "decision:" + data["decision_chat"]
                self.refs[key] = data["decision_chat"]
                self.roles[key] = "decision"
                if run:
                    self.runs[key] = run

    def _run(self, label: str, row: Row) -> str:
        runs = self.plans.get(label)
        if not runs:
            return self.runs.get(label, "")
        if len(runs) == 1:
            return next(iter(runs))
        start, end = _stamp(row.get("at")), _stamp(row.get("billed_at"))
        for run in runs:
            if run in self.windows:
                left, right = self.windows[run]
                if left <= start <= end <= right:
                    return run
        return "shared"

    def summarize(self, data: Row) -> Row:
        roles: Row = {}
        visits: Row = {}
        runs: Row = {}
        total: Row = {}
        for row in data["sessions"].values():
            label: str = row["role"]
            role = self.roles.get(label, label)
            groups: list[Row] = [total, roles.setdefault(role, {})]
            if visit := self.visits.get(label):
                groups.append(visits.setdefault(visit, {}))
            if run := self._run(label, row):
                groups.append(runs.setdefault(run, {}))
            counts = row["counts"]
            if (
                "totalTokens" not in counts
                and {"inputTokens", "outputTokens"} <= counts.keys()
            ):
                counts = {
                    **counts,
                    "totalTokens": counts["inputTokens"] + counts["outputTokens"],
                }
            for group in groups:
                group["sessions"] = group.get("sessions", 0) + 1
                if "totalTokens" not in counts:
                    group["tokens_partial"] = True
                for key, value in counts.items():
                    group[key] = group.get(key, 0) + value
                if "nano_aiu" in row:
                    group["nano_aiu"] = group.get("nano_aiu", 0) + row["nano_aiu"]
                if "nano_credits" in row:
                    group["nano_credits"] = (
                        group.get("nano_credits", 0) + row["nano_credits"]
                    )
                if row.get("stale"):
                    group["stale"] = True
                if row.get("billing") != "complete":
                    group["partial"] = True
        for label in data["unavailable"]:
            if not any(row["role"] == label for row in data["sessions"].values()):
                groups = [total, roles.setdefault(self.roles.get(label, label), {})]
                if visit := self.visits.get(label):
                    groups.append(visits.setdefault(visit, {}))
                if run := self._run(label, {}):
                    groups.append(runs.setdefault(run, {}))
                for group in groups:
                    group.update(partial=True, tokens_partial=True)
        return {**data, "total": total, "roles": roles, "visits": visits, "runs": runs}
