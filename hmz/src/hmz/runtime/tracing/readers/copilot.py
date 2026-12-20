"""Read messages from sessions recorded by a locally configured Copilot ACP CLI."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.coganchor import backends
from hmz.runtime.tracing.session import mapping, records, summarize

if TYPE_CHECKING:
    from hmz.model.epics import Session


def transcript(session: Session) -> dict[str, Any] | None:
    """Only read the exact local session under the CLI's declared state directory."""
    backend = session.backend
    if (
        not (backend == "copilot" or backend.startswith("copilot-"))
        or session.harness not in {"", "local"}
        or session.provider not in {"", "local"}
        or not re.fullmatch(r"[\w-]+", session.ident)
    ):
        return None
    for directory in backends.declared(backend)[1]:
        root = Path(directory).expanduser()
        if not root.is_absolute() or root.name != ".copilot":
            continue
        path = root / "session-state" / session.ident / "events.jsonl"
        try:
            if not path.resolve().is_relative_to(root.resolve()):
                continue
            actions = _messages(path)
        except OSError:
            continue
        if actions:
            return {
                "key": f"{backend}:{session.ident}",
                "agent": session.agent,
                "actions": actions,
            }
    return None


def _messages(path: Path) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for event in records(path):
        kind = event.get("type")
        if kind not in ("user.message", "assistant.message") or event.get("agentId"):
            continue
        data = mapping(event.get("data"))
        text = data.get("content")
        if not isinstance(text, str) or not text or data.get("agentId"):
            continue
        at = str(event.get("timestamp"))
        try:
            start = datetime.fromisoformat(at).timestamp()
        except (ValueError, OverflowError, OSError):
            continue
        user = kind == "user.message"
        actions.append(
            {
                "category": "turn" if user else "message",
                "name": ("turn: " if user else "say: ") + summarize(text),
                "at": at,
                "start": start,
                "seconds": 0.0,
                "args": {"prompt" if user else "text": text},
            }
        )
    return actions
