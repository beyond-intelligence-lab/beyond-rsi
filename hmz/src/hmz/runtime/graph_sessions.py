"""Graph planning context and cumulative token budgets."""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING, Any

from hmz.rpc import RpcError
from hmz.sessions.graph import converse, native, snapshots
from hmz.sessions.usage import ADAPTERS

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sessions.client import ChatClient

type Data = dict[str, Any]
_RESET_AFTER = 2


def token_counts(client: ChatClient, chat: str) -> dict[str, int]:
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


def planner_chat(previous: dict[str, str], failures: int) -> str:
    """Return the chat that will receive the next plan, or empty for a fresh one."""
    if previous.get("op") == "invalid" and failures in {0, _RESET_AFTER}:
        return ""
    return previous.get("chat", "")


class PlannerContext:
    """One exploration's last delivered state, never shared across graphs or runs."""

    def __init__(self) -> None:
        self.chat = ""
        self.session = ""
        self.used = 0
        self.state: Data = {}

    def _identity(self, client: ChatClient, chat: str) -> tuple[str, int]:
        try:
            sessions = client.chats.get(chat).said.get("sessions", [])
            ident = sessions[-1].get("ident") if sessions else None
            if ident:
                for adapter in ADAPTERS.values():
                    snapshot = adapter.read(ident)
                    if snapshot:
                        used = snapshot.get("context", {}).get("used")
                        return ident, used if type(used) is int else 0
                return ident, 0
        except (OSError, ValueError, RuntimeError, RpcError):
            pass
        return "", 0

    def prompt(
        self, client: ChatClient, chat: str, prefix: str, request: str, state: Data
    ) -> str:
        """Refresh the briefing on session change or observed context shrinkage."""
        ident, used = self._identity(client, chat) if chat else ("", 0)
        warm = bool(chat and chat == self.chat and ident and ident == self.session)
        warm = warm and used >= self.used
        view = state.copy()
        if warm:
            prefix = ""
            if used and self.used and state["run"]["status"] == "running":
                for key in ("jobs", "queue", "edges", "visits", "nodes", "questions"):
                    view[key] = {
                        k: v
                        for k, v in state[key].items()
                        if self.state[key].get(k) != v
                    }
                view["since_revision"] = self.state["revision"]
                request += (
                    "Jobs, queue, edges, visits, nodes and questions contain only new "
                    "or changed entries since the indicated revision. Replace changed rows; "
                    "retain omitted rows. Other fields are current. "
                )
        self.session, self.used, self.state = ident, used, state
        return prefix + request + "State:\n" + json.dumps(view, ensure_ascii=False)

    def delivered(self, client: ChatClient, chat: str) -> None:
        if chat and chat != self.chat:
            self.session, self.used = self._identity(client, chat)
        self.chat = chat


def planner_turn(
    client: ChatClient,
    repo: str,
    agent: str,
    prompt: str,
    previous: dict[str, str],
    failures: int,
    *,
    context: PlannerContext | None = None,
    opened: Callable[[str, str, str], None] | None = None,
    prefix: str = "",
    state: Data | None = None,
) -> tuple[str, str]:
    """Rotate a rejected session after two errors or when starting over."""
    chat = planner_chat(previous, failures)
    if not chat and previous.get("chat"):
        with contextlib.suppress(ValueError, OSError, RuntimeError):
            client.chats.rest(previous["chat"])
    if state is None:
        return converse(client, repo, agent, prompt, chat, opened=opened)
    if context is None or not native(agent):
        prompt = prefix + prompt + "State:\n" + json.dumps(state, ensure_ascii=False)
        return converse(client, repo, agent, prompt, chat, opened=opened)
    prompt = context.prompt(client, chat, prefix, prompt, state)
    answer, chat = converse(client, repo, agent, prompt, chat, opened=opened)
    context.delivered(client, chat)
    return answer, chat
