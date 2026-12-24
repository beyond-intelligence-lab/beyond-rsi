"""Chats, and the sessions a harness ran on its own (`chat.*`, `chat.harness.*`).

A chat is one conversation with one assistant, written down under a
name -- its id -- and held, while anybody talks to it, by a host of its own on a chat slot of
its workspace. So there are two ways of naming one, and the methods of a daemon take one or
the other: what is done to the chat as it is written down (`get`, `rename`, `fork`, `delete`)
takes its id, and what is done to it where it is held (`say`, `stop`, `set`, `move`) takes its
workspace and slot. :meth:`Chats.hold` is the way from the first to the second.

A turn is told to whoever follows the chat's host (`epic.attach`, `epic.event`), which
:class:`Turn` does: :meth:`Chats.follow` for a host already known, and :meth:`Chats.ask` for
the whole of saying a line to a chat by its id and hearing what it answers.

    with Client.local() as client:
        started = client.chats.start(workspace, "what is here?", agent="claude/MODEL")
        with client.chats.follow(started.workspace, started.slot) as turn:
            for message in turn:
                ...
        print(turn.answer)
        with client.chats.ask(started.chat, "and how is it tested?") as turn:
            print(turn.wait())
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from hmz.sessions.chats import (
    Chat,
    Conversation,
    Held,
    Permission,
    Prefer,
    Started,
    Turn,
    chat_record,
)

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = [
    "Catalogue",
    "Chat",
    "Chats",
    "Entry",
    "Harness",
    "HarnessSession",
    "Held",
    "Listed",
    "Sessions",
    "Started",
    "Turn",
]


@dataclass(frozen=True)
class Listed:
    """One page of the chats written down, newest begun first."""

    chats: tuple[Chat, ...]
    total: int
    """How many there are in all, this page and the others."""
    offset: int
    limit: int


@dataclass(frozen=True)
class Entry:
    """One thing a line of a chat can start with."""

    sigil: str
    """`/`, `$`, `!` or `@`."""
    name: str
    about: str
    how: str
    """How a native entry is served: `pass`, `call`, `emulate`, `refuse`; "" for the rest."""
    source: str
    """`native` for the harness's own, `hmz` for a name hmz keeps, `flow` for a flow."""


@dataclass(frozen=True)
class Catalogue:
    """What a chat's lines can start with, and how the chat is set."""

    entries: tuple[Entry, ...]
    prefer: str
    """What a `$` name both a native entry and a flow answer to runs: `native` or `flow`."""
    prefer_from: str
    """`chat` where the chat overrides the setting, `settings` otherwise."""
    permission: str | None
    """The chat's permission as last set; None for an Ai-chan conversation."""
    listed: bool
    """Whether the catalogue is all its harness lists, which it is once a turn was taken."""


@dataclass(frozen=True)
class HarnessSession:
    """One session a harness ran on its own in a workspace."""

    id: str
    harness: str
    title: str
    workspace: str
    model: str
    began: str
    updated: str
    continuable: bool
    """Whether :meth:`Harness.adopt` can go on from it in a chat."""
    trace: Any = None
    """What was said in it, where it was asked for."""


@dataclass(frozen=True)
class Sessions:
    """One page of a workspace's harness sessions, last written first."""

    sessions: tuple[HarnessSession, ...]
    total: int
    offset: int
    limit: int


def _session(said: Mapping[str, Any]) -> HarnessSession:
    return HarnessSession(
        id=str(said["id"]),
        harness=str(said["harness"]),
        title=str(said["title"]),
        workspace=str(said["workspace"]),
        model=str(said["model"]),
        began=str(said["began"]),
        updated=str(said["updated"]),
        continuable=bool(said["continuable"]),
        trace=said.get("trace"),
    )


class Harness(Family):
    """The sessions each harness ran on its own in a workspace (`chat.harness.*`)."""

    METHODS: ClassVar = ("chat.harness.list", "chat.harness.get", "chat.harness.adopt")

    def list(
        self, workspace: str, *, offset: int | None = None, limit: int | None = None
    ) -> Sessions:
        """The harness sessions of a workspace, last written first.

        Args:
          workspace: The workspace, as an absolute path of the daemon's machine.
          offset: How many to pass over, None for none.
          limit: How many at most, None for the daemon's 50; at most 200.
        """
        said = self._call(
            "chat.harness.list", workspace=workspace, offset=offset, limit=limit
        )
        return Sessions(
            tuple(_session(one) for one in said["sessions"]),
            int(said["total"]),
            int(said["offset"]),
            int(said["limit"]),
        )

    def get(
        self, workspace: str, harness: str, session: str, *, trace: bool | None = None
    ) -> HarnessSession:
        """One harness session, and with `trace` what was said in it.

        Raises:
          hmz.sdk.Refused: 404 if it is no harness session of the workspace.
        """
        return _session(
            self._call(
                "chat.harness.get",
                workspace=workspace,
                harness=harness,
                session=session,
                trace=trace,
            )
        )

    def adopt(
        self,
        workspace: str,
        harness: str,
        session: str,
        *,
        agent: str | None = None,
        idem: str | None = None,
    ) -> str:
        """Makes a chat that goes on from a copy of a harness session.

        Args:
          workspace: The workspace the session worked in.
          harness: The harness that kept it.
          session: The id its harness gave it.
          agent: An agent of that harness to go on with, None for the session's own model.
          idem: The key this is done once under.

        Returns:
          The new chat's name.

        Raises:
          hmz.sdk.Refused: 409 if a session of that harness cannot be continued.
        """
        said = self._call(
            "chat.harness.adopt",
            workspace=workspace,
            harness=harness,
            session=session,
            agent=agent,
            idem=idem,
        )
        return str(said["chat"])


class Chats(Conversation):
    """Chats, and the sessions a harness ran on its own."""

    METHODS: ClassVar = (
        "chat.start",
        "chat.say",
        "chat.commands",
        "chat.set",
        "chat.move",
        "chat.stop",
        "chat.list",
        "chat.get",
        "chat.rename",
        "chat.agent",
        "chat.fork",
        "chat.archive",
        "chat.unarchive",
        "chat.backup",
        "chat.delete",
    )

    @property
    def harness(self) -> Harness:
        """The sessions each harness ran on its own, which a chat can go on from."""
        return Harness(self._client)

    def commands(self, workspace: str, slot: str) -> Catalogue:
        """What the lines of a chat can start with, and its preference and permission."""
        said = self._call("chat.commands", workspace=workspace, slot=slot)
        return Catalogue(
            tuple(
                Entry(
                    str(one["sigil"]),
                    str(one["name"]),
                    str(one["about"]),
                    str(one["how"]),
                    str(one["source"]),
                )
                for one in said["entries"]
            ),
            str(said["prefer"]),
            str(said["prefer_from"]),
            None if said["permission"] is None else str(said["permission"]),
            bool(said["listed"]),
        )

    def set(
        self,
        workspace: str,
        slot: str,
        *,
        prefer: Prefer | None = None,
        permission: Permission | None = None,
        idem: str | None = None,
    ) -> None:
        """Overrides a chat's preference for `$` names, or sets its permission.

        The permission holds from the chat's next turn.

        Raises:
          hmz.sdk.Refused: 400 where neither is given or one is not a value it takes.
        """
        self._call(
            "chat.set",
            workspace=workspace,
            slot=slot,
            prefer=prefer,
            permission=permission,
            idem=idem,
        )

    def move(
        self, workspace: str, slot: str, env: str, *, idem: str | None = None
    ) -> str:
        """Moves a chat to another env, between turns.

        Args:
          workspace: The chat's workspace.
          slot: The slot of the host holding it.
          env: The env, as `-e` writes one after `<role>=`.
          idem: The key this is done once under.

        Returns:
          Where the chat works from then on, written likewise.

        Raises:
          hmz.sdk.Refused: 409 while a turn is open, or where the env cannot be reached.
        """
        said = self._call(
            "chat.move", workspace=workspace, slot=slot, env=env, idem=idem
        )
        return str(said["env"])

    def list(
        self,
        *,
        workspace: str | None = None,
        archived: bool | None = None,
        q: str | None = None,
        offset: int | None = None,
        limit: int | None = None,
    ) -> Listed:
        """The chats written down, newest begun first.

        Args:
          workspace: Only that workspace's chats, None for every workspace's.
          archived: True for the archived chats alone; otherwise those not archived.
          q: Text found in the title, the first message or the name.
          offset: How many to pass over, None for none.
          limit: How many at most, None for the daemon's 50; at most 200.
        """
        said = self._call(
            "chat.list",
            workspace=workspace,
            archived=archived,
            q=q,
            offset=offset,
            limit=limit,
        )
        return Listed(
            tuple(chat_record(one) for one in said["chats"]),
            int(said["total"]),
            int(said["offset"]),
            int(said["limit"]),
        )

    def rename(self, chat: str, title: str, *, idem: str | None = None) -> Chat:
        """Changes a chat's title, and returns the chat as it then is."""
        return chat_record(self._call("chat.rename", chat=chat, title=title, idem=idem))

    def agent(self, chat: str, agent: str, *, idem: str | None = None) -> Chat:
        """Carries a chat on with another model or effort of its own harness and account.

        Raises:
          hmz.sdk.Refused: 409 for an agent of another harness or account.
        """
        return chat_record(self._call("chat.agent", chat=chat, agent=agent, idem=idem))

    def fork(self, chat: str, *, idem: str | None = None) -> str:
        """Makes a chat that goes on from a copy of this one's conversation so far.

        Returns:
          The new chat's name.

        Raises:
          hmz.sdk.Refused: 409 while the chat's turn is open.
        """
        return str(self._call("chat.fork", chat=chat, idem=idem)["chat"])

    def archive(self, chat: str, *, idem: str | None = None) -> Chat:
        """Archives a chat, which hides it from the list."""
        return chat_record(self._call("chat.archive", chat=chat, idem=idem))

    def unarchive(self, chat: str, *, idem: str | None = None) -> Chat:
        """Puts an archived chat back in the list."""
        return chat_record(self._call("chat.unarchive", chat=chat, idem=idem))

    def backup(
        self,
        chat: str,
        *,
        to: Sequence[str] | None = None,
        idem: str | None = None,
    ) -> list[str]:
        """Backs a chat up, queued and not waited on.

        Args:
          chat: The chat's name.
          to: The names of the targets, None for those the chat was started with.
          idem: The key this is done once under.

        Returns:
          The targets it was queued for.

        Raises:
          hmz.sdk.Refused: 400 for a target that is none, 409 where there is no target.
        """
        said = self._call(
            "chat.backup", chat=chat, to=None if to is None else list(to), idem=idem
        )
        return [str(one) for one in said["queued"]]

    def delete(self, chat: str, *, idem: str | None = None) -> None:
        """Removes a chat and the sessions it kept, for good.

        Raises:
          hmz.sdk.Refused: 409 while the chat's turn is open.
        """
        self._call("chat.delete", chat=chat, idem=idem)

    def remembered(self, workspace: str) -> str:
        """The chat agent a workspace remembers (`settings.get`), "" where it has none."""
        said = self._call("settings.get", workspace=workspace)
        return str(said.get("chat") or "")
