"""A local chat connection shared by the SDK and daemon graph jobs."""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Self

from hmz.reach.daemons import Client as Session

if TYPE_CHECKING:
    from hmz.rpc import Kind

    from .chats import Conversation

_PATIENCE = 10.0


class ChatClient(Session):
    """A daemon session exposing only the chat operations used by graph jobs."""

    @classmethod
    def local(cls, *, name: str = "", kind: Kind = "sdk", newest: bool = False) -> Self:
        """A session with this machine's daemon over `unix:`, started where none runs.

        Ai-chan (`kind` `ai-chan`) reaches it over the scoped link `HUMANIZE_AICHAN_LINK`
        names instead, and starts no daemon.

        Args:
          name: What this client is called, "" for this machine's host name.
          kind: What it is: `sdk`, `cli`, `tui`, `ai-chan`.
          newest: Whether hello asks the daemon to learn the newest release first, where it
            never did, so that `newer` says which is: a few seconds at most.

        Raises:
          OSError: If the daemon cannot be reached or started, or speaks another protocol --
            `EADDRINUSE`, saying so -- and, for `ai-chan`, where no scoped link is named.
        """
        from hmz.rpc.pipe import SocketPipe

        if kind == "ai-chan":
            from hmz.reach.unix import linked

            one = linked()
        else:
            from hmz import where
            from hmz.reach.local import start

            start()
            one = where.connects(where.at(), _PATIENCE)
        one.settimeout(None)
        return cls.over(
            SocketPipe(one, trusted=True), name=name, kind=kind, newest=newest
        )

    @functools.cached_property
    def chats(self) -> Conversation:
        """Start, resume and follow local conversations."""
        from .chats import Conversation

        return Conversation(self)
