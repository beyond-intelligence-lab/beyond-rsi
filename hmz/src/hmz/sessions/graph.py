"""Read-only graph conversations and metering shared by the console and planner."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from hmz.model.graph import GRAPH_STREAM, check_agent
from hmz.sessions.usage import ADAPTERS, CodexUsage

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sessions.client import ChatClient

type Data = dict[str, Any]


def native(agent: str) -> bool:
    """Context management belongs to the harness, independent of metering."""
    name = agent.split("/", 1)[0].split("@", 1)[0]
    return name in {"copilot", "codex"} or name.startswith("copilot-")


def snapshots(client: ChatClient, chat: str) -> dict[str, Data]:
    """Resolve native session IDs from a chat record, not the displayed agent alias."""
    result: dict[str, Data] = {}
    if not chat:
        return result
    for entry in client.chats.get(chat).said.get("sessions", []):
        ident = entry.get("ident")
        if ident:
            for adapter in ADAPTERS.values():
                if snapshot := adapter.read(ident):
                    result[f"{adapter.name}:{ident}"] = snapshot
    return result


def converse(
    client: ChatClient,
    repo: str,
    agent: str,
    prompt: str,
    chat: str = "",
    *,
    progress: Callable[[str, str], None] | None = None,
    opened: Callable[[str, str, str], None] | None = None,
) -> tuple[str, str]:
    """Keep native chats warm. A new unsupported chat is released after its turn."""
    chats = client.chats
    if progress is not None:
        prompt = GRAPH_STREAM + prompt.removeprefix("Graph console A. ")
    if chat:
        saved = chats.get(chat)
        check_agent(saved.agent, agent)
        if saved.permission != "read-only":
            raise ValueError("Graph conversations require a read-only chat.")
        turn = chats.ask(chat, prompt)
    else:
        started = chats.start(
            repo, prompt, agent=agent, permission="read-only", remember=False
        )
        chat = started.chat
        turn = chats.follow(started.workspace, started.slot)
    with turn:
        if opened is not None:
            opened(chat, turn.workspace, turn.slot)
        if progress is None:
            answer = turn.wait()
        else:
            for message in turn:
                if message.get("type") != "event" or message.get("whose"):
                    continue
                kind = message.get("kind")
                if kind in ("text", "tool"):
                    progress(str(kind), str(message.get("text") or ""))
            answer = turn.answer
    if not turn.done or turn.failed or not answer:
        raise ValueError(
            turn.failed
            or (turn.ended and turn.ended[1])
            or " ".join(turn.notes)
            or "No answer from graph agent."
        )
    if not native(agent) and not snapshots(client, chat):
        with contextlib.suppress(ValueError, OSError):
            chats.rest(chat)
        return answer, ""
    return answer, chat


def totals(
    client: ChatClient,
    refs: dict[str, str],
    *,
    billing: Callable[[Data], Data] | None = None,
    codex_account: str = "",
) -> Data:
    """Deduplicate sessions across turns; never add context or cache to total tokens."""
    sessions: dict[str, Data] = {}
    missing: list[str] = []
    counts: dict[str, int] = {}
    for label, chat in refs.items():
        try:
            entries: list[Data] = client.chats.get(chat).said.get("sessions", [])
        except (ValueError, OSError, RuntimeError):
            entries = []
        metered = False
        for entry in entries:
            ident = entry.get("ident")
            backend = entry.get("backend", "").partition("-")[0].casefold()
            providers = (
                (codex_account,)
                if backend == "codex" and codex_account
                else ("", "local")
            )
            if (
                not ident
                or entry.get("provider", "") not in providers
                or entry.get("harness", "") not in ("", "local")
            ):
                continue
            adapter = next(
                (a for a in ADAPTERS.values() if a.name.casefold() == backend), None
            )
            if not adapter:
                continue
            key = f"{adapter.name}:{ident}"
            if key in sessions:
                metered |= bool(sessions[key]["counts"])
                continue
            try:
                row = adapter.read(ident)
            except (ValueError, OSError):
                row = {}
            if isinstance(adapter, CodexUsage):
                cost = adapter.estimate(row)
            else:
                cost = billing(entry) if billing else {}
            if not row and not cost:
                continue
            metered |= bool(row.get("counts"))
            sessions[key] = {
                "role": label,
                "chat": chat,
                "context": row.get("context", {}),
                "counts": row.get("counts", {}),
                "at": entry.get("at"),
                **cost,
            }
            for metric, value in sessions[key]["counts"].items():
                counts[metric] = counts.get(metric, 0) + value
        if not metered:
            missing.append(label)
    return {"native": counts, "sessions": sessions, "unavailable": missing}
