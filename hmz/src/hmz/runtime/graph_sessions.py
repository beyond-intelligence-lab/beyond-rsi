"""Graph conversations and metering, independent of the provider wire format."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from hmz.coganchor.agents.usage import ADAPTERS, CodexUsage
from hmz.model.graph import check_agent

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk.client import Client

type Data = dict[str, Any]
_RESET_AFTER = 2


def native(agent: str) -> bool:
    """Context management belongs to the harness, independent of metering."""
    name = agent.split("/", 1)[0].split("@", 1)[0]
    return name in {"copilot", "codex"} or name.startswith("copilot-")


def snapshots(client: Client, chat: str) -> dict[str, Data]:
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


def token_counts(client: Client, chat: str) -> dict[str, int]:
    """Read cumulative session counters, without counting cache or reasoning twice."""
    result: dict[str, int] = {}
    for key, row in snapshots(client, chat).items():
        counts = row["counts"]
        total = counts.get("totalTokens")
        if total is None and {"inputTokens", "outputTokens"} <= counts.keys():
            total = counts["inputTokens"] + counts["outputTokens"]
        if type(total) is not int or total < 0:
            return {}
        result[key] = total
    return result


def converse(
    client: Client,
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
        from hmz.coganchor.agents.acp import GRAPH_STREAM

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


def planner_chat(previous: dict[str, str], failures: int) -> str:
    """Return the chat that will receive the next plan, or empty for a fresh one."""
    if previous.get("op") == "invalid" and failures in {0, _RESET_AFTER}:
        return ""
    return previous.get("chat", "")


def planner_turn(
    client: Client,
    repo: str,
    agent: str,
    prompt: str,
    previous: dict[str, str],
    failures: int,
) -> tuple[str, str]:
    """Rotate a rejected session after two errors or when starting over."""
    chat = planner_chat(previous, failures)
    if not chat and previous.get("chat"):
        with contextlib.suppress(ValueError, OSError, RuntimeError):
            client.chats.rest(previous["chat"])
    return converse(client, repo, agent, prompt, chat)


def totals(
    client: Client,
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
