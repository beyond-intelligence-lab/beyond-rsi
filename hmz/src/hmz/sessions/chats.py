"""Chat lifecycle and turn events shared by SDK callers and graph jobs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Self

from hmz.model import Refused

from .family import Family

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from types import TracebackType

    from hmz.reach.daemons import Client

    from .family import Subscription

Prefer = Literal["native", "flow"]
Permission = Literal["read-only", "workspace-write", "danger-full-access"]

#: How long a call that follows or lets go of a host is given to be answered.
_ANSWERING = 30.0

#: How often a turn waited on looks up, to see whether the daemon is still there.
_LOOKING = 0.5

#: What a refusal is coded where the chat's host has folded away, or holds another already.
_CONFLICT = 409

#: And where no host holds the slot at all.
_GONE = 404

#: How long is waited between two looks at whether a host has let a chat go.
_PAUSE = 0.05

#: How a host's `gone` begins for a frontend that fell behind, which attaches again.
_BEHIND = "too far behind"


@dataclass(frozen=True)
class Chat:
    """One chat as it is written down: a chat row."""

    id: str
    """Its name, which every method that takes `chat` takes."""
    title: str
    workspace: str
    """The workspace it is of, as an absolute path of the daemon's machine."""
    folderless: bool
    """Whether that workspace is a directory made for the chat alone."""
    workdir: str
    """Where its assistant works."""
    env: str
    """The env its assistant works in, as `-e` writes one after `<role>=`."""
    agent: str
    """Its assistant, as an agent spec."""
    model: str
    began: str
    updated: str
    state: str
    """`asking`, `turn`, `going`, `failed` or `resting`."""
    slot: str
    """The slot of the host holding it, "" for none."""
    asking: tuple[str, ...]
    """The questions its assistant waits on mid-turn, each `<run>:<question>`."""
    permission: str
    archived: bool
    said: dict[str, Any]
    """Everything the daemon answered, the above included: `spent`, and of `get` the rest."""


@dataclass(frozen=True)
class Started:
    """A chat started or carried on: its name, and the host that holds it."""

    chat: str
    workspace: str
    slot: str


@dataclass(frozen=True)
class Held:
    """Where a chat is held: what `say`, `stop`, `set`, `move` and `commands` take."""

    workspace: str
    slot: str


def chat_record(said: Mapping[str, Any]) -> Chat:
    """Decode a chat row from a daemon response."""
    return Chat(
        id=str(said["id"]),
        title=str(said["title"]),
        workspace=str(said["workspace"]),
        folderless=bool(said["folderless"]),
        workdir=str(said["workdir"]),
        env=str(said["env"]),
        agent=str(said["agent"]),
        model=str(said["model"]),
        began=str(said["began"]),
        updated=str(said["updated"]),
        state=str(said["state"]),
        slot=str(said["slot"]),
        asking=tuple(str(one) for one in said["asking"]),
        permission=str(said["permission"]),
        archived=bool(said["archived"]),
        said=dict(said),
    )


class _Attached(Family):
    """What follows a host as a frontend, and so lets one go."""

    def _detaches(self, sub: str) -> None:
        """Lets a host go (`epic.detach`); one gone already, or a session ended, is let be."""
        try:
            self._call("epic.detach", sub=sub, wait=_ANSWERING)
        except (Refused, TimeoutError):
            return


def _taken(message: Mapping[str, Any]) -> list[str]:
    """The lines one message says were taken: as an answer, or into a turn that is open."""
    kind = message.get("type")
    texts: list[Any] = []
    if kind in ("answered", "said"):
        texts = [message.get("text")]
    elif kind == "waiting":
        given: list[dict[str, Any]] = message.get("given") or []
        texts = [one.get("text") for one in given]
    elif kind == "unheld":
        texts = list(message.get("texts") or [])
    return [str(text or "").strip() for text in texts]


class Turn(_Attached):
    """One turn of a chat, as its host tells it: iterated until the turn is done.

    Iterating yields each message the host sends -- a history
    record, which carries `seq`, or a snapshot -- and ends once the chat is between turns
    again, or has ended, or its host has gone. What the turn came to is kept here as it is
    heard, so that it can be read while iterating and after. Closing it lets the host go as a
    frontend and leaves the chat as it is.
    """

    def __init__(
        self,
        client: Client,
        workspace: str,
        slot: str,
        *,
        replay: bool = True,
        line: str | None = None,
    ) -> None:
        """Follow the host for a new or resumed chat.

        Args:
          client: The client the host is followed through.
          workspace: The chat's workspace.
          slot: The slot of the host holding it.
          replay: Whether what the host has said so far is heard first: so for a host just
            started, whose turn may be under way, and not for one that held the chat before
            the line this turn answers was said.
          line: The line this turn answers, where it is said to a host that held the chat
            already: nothing is kept of what the host says until it says that line was
            taken, so that a turn open before it is not heard as the one answering it.

        Raises:
          hmz.model.Refused: If the host has folded away or cannot be attached to.
        """
        self.workspace = workspace
        self.slot = slot
        self.answer: str | None = None
        """What the turn answered, as its last `result` says; None where none has."""
        self.failed = ""
        """What the harness said where the turn failed, "" where it did not."""
        self.notes: list[str] = []
        """What the chat said beside an answer: why a line was refused, that the conversation
        is a new one."""
        self.ended: tuple[str, str] | None = None
        """How the chat ended and why, where it did: `ended.how` and `ended.why`, or `gone`
        and what the host said as it let go."""
        self.done = False
        """Whether the turn was taken and the chat is between turns."""
        super().__init__(client)
        # Whether the line has been seen taken -- a turn going or answering, or the chat
        # asking for its next line: a `turn` of `done` before any is a chat whose turn has
        # not opened yet, not one whose turn is done.
        self._going = False
        self._state = ""
        self._line = None if line is None else line.strip()
        # Where the subscription has got to, to attach again from where it was left.
        self._since: dict[str, Any] | None = None
        self._told: Subscription | None = None
        self._attaches(replay=replay)

    def _attaches(self, *, replay: bool) -> None:
        self._listens()
        said = self._call(
            "epic.attach",
            workspace=self.workspace,
            slot=self.slot,
            replay=None if replay else False,
            since=None if self._since is None else dict(self._since),
            wait=_ANSWERING,
        )
        self._told = self._heard("epic.event", str(said["sub"]))

    def __iter__(self) -> Iterator[Mapping[str, Any]]:
        """Each message of the turn, until it is done or the chat has ended.

        Raises:
          ConnectionError: If the session with the daemon ended meanwhile.
          hmz.model.Refused: If the host let go of this for falling behind and could not be
            attached to again.
        """
        while not self.done and self.ended is None and self._told is not None:
            told = self._told.next(_LOOKING)
            if told is None:
                if self._client.wait(0):
                    raise ConnectionError("the session with the daemon ended")
                continue
            message: Any = told.get("message")
            if not isinstance(message, dict):
                continue
            behind = self._takes(message)  # pyright: ignore[reportUnknownArgumentType]
            yield message
            if behind:
                # The host ended the subscription; the next goes on from where it got to.
                self._told.close()
                self._attaches(replay=True)

    def wait(self) -> str | None:
        """Hears the turn out, and returns what it answered."""
        for _ in self:
            pass
        return self.answer

    def _takes(self, message: Mapping[str, Any]) -> bool:
        """Keeps what one message says of the turn; whether the host says to attach again."""
        kind, seq = message.get("type"), message.get("seq")
        if kind == "welcome":
            self._since = {"epoch": message.get("epoch"), "seq": 0}
        elif isinstance(seq, int) and self._since is not None:
            self._since["seq"] = seq
        if self._line is not None:
            # Whatever is said before the line is taken is of a turn before it.
            # An answer is taken whatever it is recorded as: the number of an option is
            # written down as the option.
            if kind == "answered" or self._line in _taken(message):
                self._line, self._going = None, True
            elif kind == "run":
                self._state = str(message.get("turn") or "")
        elif kind == "event":
            if message.get("kind") == "result":
                self._going = True
                self.answer = str(message.get("text") or "").strip()
                self._settles()
            elif message.get("kind") == "failed":
                self.failed = str(message.get("text") or "")
        elif kind == "asked" and message.get("mode") == "listen":
            # The chat asks for its next line, so the one it was said is taken, by a turn or
            # by none: a `!` command it ran, or a line it refused, which it says why of here
            # alone. Ahead of what a turn answered it says what only the conversation says.
            said = str(message.get("text") or "").strip()
            if self.answer is not None:
                said = said.removesuffix(self.answer).strip()
            elif self.failed:
                said = ""
            if said:
                self.notes.append(said)
            self._going = True
            self._settles()
        elif kind == "run":
            self._state = str(message.get("turn") or "")
            if self._state == "running":
                self._going = True
            self._settles()
        if kind == "ended":
            self.ended = (str(message.get("how") or ""), str(message.get("why") or ""))
        elif kind == "gone":
            why = str(message.get("why") or "")
            if why.startswith(_BEHIND):
                return True
            self.ended = ("gone", why)
        return False

    def _settles(self) -> None:
        if self._state == "done" and self._going:
            self.done = True

    def close(self) -> None:
        """Lets the host go as a frontend; the chat goes on as it is."""
        told, self._told = self._told, None
        if told is not None:
            # Let go first, so that nothing is said to a subscription nobody hears.
            self._detaches(told.sub)
            told.close()

    def __enter__(self) -> Self:
        """Follows the turn for as long as the block runs."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        why: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Lets the host go, however the block ended."""
        self.close()


class Conversation(_Attached):
    """Open and follow one chat using a daemon session."""

    def start(
        self,
        workspace: str | None,
        task: str,
        *,
        agent: str | None = None,
        resume: str | None = None,
        prefer: Prefer | None = None,
        permission: Permission | None = None,
        worktree: bool | None = None,
        env: str | None = None,
        remember: bool | None = None,
        slot: str = "chat:",
        idem: str | None = None,
    ) -> Started:
        """Starts a chat on a host of its own, or carries one on.

        Args:
          workspace: The workspace, as an absolute path of the daemon's machine; None for
            no folder, where the daemon makes a directory for the chat alone.
          task: Its first message, or the one that carries it on; empty only with `resume`,
            which carries the chat on with nothing said.
          agent: Its assistant, as an agent spec; with `resume`, None for the chat's own.
          resume: The name of a chat of the workspace to carry on.
          prefer: What a `$` name both a native entry and a flow answer to runs.
          permission: What its assistant may change, None for `workspace-write` or, with
            `resume`, what the chat records.
          worktree: Whether its assistant works in a new git worktree of the workspace.
          env: The env its assistant works in, as `-e` writes one after `<role>=`; with
            `resume`, where the chat is carried on, which moves it.
          remember: Whether `agent` is written as the workspace's chat agent.
          slot: The chat slot it is started on, `chat:` alone for a new one.
          idem: The key this is done once under.

        Raises:
          hmz.model.Refused: Where the daemon refuses the start, in its words.
        """
        sub = None
        if workspace is None:
            # A directory made for the chat alone, with a chat's host of its own there,
            # which the chat then starts on.
            self._listens()
            made = self._call(
                "epic.attach", slot=slot, scratch=True, replay=False, wait=_ANSWERING
            )
            workspace, slot, sub = (
                str(made["workspace"]),
                str(made["slot"]),
                made["sub"],
            )
        try:
            said = self._call(
                "chat.start",
                workspace=workspace,
                slot=slot,
                agent=agent,
                task=task,
                resume=resume,
                prefer=prefer,
                permission=permission,
                worktree=worktree,
                env=env,
                remember=remember,
                idem=idem,
            )
        finally:
            if sub is not None:
                # Nothing of that host is heard here: whoever follows the chat attaches.
                self._detaches(str(sub))
                self._heard("epic.event", str(sub)).close()
        return Started(str(said["chat"]), workspace, str(said["slot"]))

    def hold(self, chat: str) -> Held:
        """Where a chat is held, carried on with nothing said where no host holds it.

        What `say`, `stop`, `set`, `move` and `commands` take is a workspace and a slot,
        and a chat nobody talks to has no slot. This gives it one: its host then stands by
        between turns, and folds away again if nothing is said.

        Args:
          chat: The chat's name.

        Raises:
          hmz.model.Refused: 404 if there is no such chat.
        """
        one = self.get(chat)
        if one.slot:
            return Held(one.workspace, one.slot)
        started = self.start(one.workspace, "", resume=chat)
        return Held(started.workspace, started.slot)

    def say(
        self, workspace: str, slot: str, text: str, *, idem: str | None = None
    ) -> None:
        """Says the next line of a chat where it is held; an empty line ends it there.

        Raises:
          hmz.model.Refused: 400 for a line the frontend serves, 404 where no host holds the
            slot, 409 where the chat has folded away.
        """
        self._call("chat.say", workspace=workspace, slot=slot, text=text, idem=idem)

    def rest(self, chat: str, *, seconds: float = 10.0) -> bool:
        """Ends a chat on the host that holds it, and waits for that host to let it go.

        An empty line ends a chat where it is held; the chat is
        then carried on by whoever next says something to it. For a program that has heard
        the turn it asked for and will say no more.

        Args:
          chat: The chat's name.
          seconds: How long the host is given to let go.

        Returns:
          Whether no host holds the chat now.

        Raises:
          hmz.model.Refused: 404 if there is no such chat.
        """
        import time

        one = self.get(chat)
        if one.slot:
            try:
                self.say(one.workspace, one.slot, "")
            except Refused as why:
                # Folded away already, which is what was wanted of it.
                if why.code not in (_CONFLICT, _GONE):
                    raise
        until = time.monotonic() + seconds
        while one.slot and time.monotonic() < until:
            time.sleep(_PAUSE)
            one = self.get(chat)
        return not one.slot

    def follow(
        self,
        workspace: str,
        slot: str,
        *,
        replay: bool = True,
        line: str | None = None,
    ) -> Turn:
        """Follows the host that holds a chat, to hear its turn as it is taken.

        Args:
          workspace: The chat's workspace.
          slot: The slot of the host holding it.
          replay: Whether what the host has said so far is heard first. Right for a host
            :meth:`start` just started; wrong for one a line is about to be said to, whose
            last turn would be heard as this one.
          line: The line about to be said to that host, which the turn heard is then the
            one that takes.

        Raises:
          hmz.model.Refused: 409 if the host has folded away.
        """
        return Turn(self._client, workspace, slot, replay=replay, line=line)

    def ask(self, chat: str, text: str, *, idem: str | None = None) -> Turn:
        """Says a line to a chat by its name, and follows the turn that answers it.

        The chat is held first (:meth:`hold`), so that the line is said to a host either
        way, and what the daemon refuses of a line it refuses of this one.

        Args:
          chat: The chat's name.
          text: The line, which says something.
          idem: The key the line is said once under.

        Returns:
          The turn, to iterate or :meth:`Turn.wait` on.

        Raises:
          hmz.model.Refused: 404 if there is no such chat, and as `chat.say` refuses.
        """
        for again in (True, False):
            held = self.hold(chat)
            try:
                turn = self.follow(held.workspace, held.slot, replay=False, line=text)
            except Refused as why:
                # Folded away since it was read: held again, once.
                if again and why.code == _CONFLICT:
                    continue
                raise
            try:
                self.say(held.workspace, held.slot, text, idem=idem)
            except Refused as why:
                turn.close()
                if again and why.code == _CONFLICT:
                    continue
                raise
            return turn
        raise AssertionError("unreachable")

    def stop(self, workspace: str, slot: str, *, idem: str | None = None) -> None:
        """Stops a chat's open turn, leaving the chat between turns.

        Raises:
          hmz.model.Refused: 409 while no turn is open.
        """
        self._call("chat.stop", workspace=workspace, slot=slot, idem=idem)

    def get(self, chat: str, *, trace: bool | None = None) -> Chat:
        """One chat, whole; with `trace`, what was said in it, as `said["trace"]`.

        Raises:
          hmz.model.Refused: 404 if there is no such chat.
        """
        return chat_record(self._call("chat.get", chat=chat, trace=trace))
