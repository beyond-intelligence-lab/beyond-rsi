"""Transient terminal frames; the transcript contains only completed replies."""

from __future__ import annotations

import json
import time
from collections import deque
from itertools import pairwise
from typing import Any, cast

from pydantic_core import from_json
from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner
from rich.text import Text

from hmz.cli.graph_views import Notice, blockers, credit_unit, proposals, run_label
from hmz.cli.output import colours
from hmz.model.agents import parted

type Row = dict[str, Any]

_LEVELS = {"ERROR": "red", "WARNING": "yellow", "STATUS": "cyan"}


def _model(agent: str) -> str:
    model, effort = parted(agent.partition("/")[2])
    return f"model: {model or 'default'} · effort: {effort or 'default'}"


def _draft(buffer: str, cursor: int) -> Text:
    line = Text("❯ ", style="bold cyan")
    line.append(buffer[:cursor], style="default")
    tail = buffer[cursor:]
    if not tail or tail.startswith("\n"):
        line.append(" ", style="reverse")
    else:
        line.append(tail[0], style="reverse")
        tail = tail[1:]
    line.append(tail, style="default")
    return line


def _answer(raw: str) -> str:
    try:
        value: object = json.loads(
            raw.strip().removeprefix("```json").removesuffix("```")
        )
    except ValueError:
        return ""
    if not isinstance(value, dict):
        return ""
    reply = cast("Row", value)
    text = reply.get("text")
    if isinstance(text, str) and text:
        return text
    if reply.get("view") in ("/graph", "/research", "/pending", "/help"):
        return f"Displayed {reply['view']}"
    return "Proposed actions (history only)" if reply.get("actions") else ""


def recent(chat: Row, memory: list[str]) -> list[tuple[str, str]]:
    """Recover only completed foreground exchanges, never executable plans."""
    turns: deque[tuple[str, str]] = deque(maxlen=8)
    keys = {f"{s['backend']}:{s['ident']}" for s in chat.get("sessions", [])}
    for session in chat.get("trace", []):
        if session.get("key") not in keys:
            continue
        user = ""
        for action in session["actions"]:
            args = action["args"]
            if action["category"] == "turn":
                prompt = args.get("prompt")
                user = (
                    prompt.partition("\nUser: ")[2]
                    if isinstance(prompt, str)
                    and prompt.startswith("Graph console A. ")
                    else ""
                )
            elif action["category"] == "message" and user:
                text = args.get("text")
                if isinstance(text, str) and (reply := _answer(text)):
                    turns.append((user, reply))
                    user = ""
    if not chat:
        for question, answer in pairwise(memory):
            if (
                question.startswith("User: ")
                and answer.startswith("A: ")
                and (reply := _answer(answer[3:]))
            ):
                turns.append((question[6:], reply))
    return list(turns)


def preview(raw: str) -> str:
    """Expose just the JSON string in text, even while an escape is incomplete."""
    try:
        value: object = from_json(
            raw.lstrip().removeprefix("```json").lstrip(),
            allow_partial="trailing-strings",
        )
    except ValueError:
        return ""
    if not isinstance(value, dict):
        return ""
    text = cast("dict[str,object]", value).get("text")
    return text if isinstance(text, str) else ""


class Terminal:
    """A single foreground stream and the prompt below the current transcript."""

    def __init__(self, graph: str, agent: str = "") -> None:
        self.console = Console(no_color=not colours(), highlight=False, emoji=False)
        self.graph = graph
        self.model = _model(agent)
        self.status = ""
        self.reviews: dict[str, Row] = {}
        self.announced: set[str] = set()
        self.waits: dict[str, Notice] = {}
        self.shown: dict[str, Notice] = {}
        self.context = ""
        self.credits = f"{credit_unit(agent)} …"
        self.tools: deque[str] = deque(maxlen=8)
        self.calls = 0
        self.expanded = False
        self.raw = ""
        self.started = 0.0
        self.spinner = Spinner("dots", style="cyan")
        self.draft: tuple[str, int] = ("", 0)

    def update(self, state: dict[str, Any]) -> None:
        mode = "paused" if state["paused"] else run_label(state["run"])
        running = sum(j["status"] == "running" for j in state["jobs"].values())
        run = state["run"]
        other = ""
        if run.get("agent") and run.get("status") in {
            "running",
            "draining",
            "finalizing",
        }:
            model = _model(run["agent"])
            if model != self.model:
                other = f" ({model})"
        self.status = f"B: {mode}{other}  ·  {running} active jobs"
        self.reviews = proposals(state)
        self.announced.intersection_update(self.reviews)
        self.waits = blockers(state)
        self.shown = {k: v for k, v in self.shown.items() if self.waits.get(k) == v}

    def announce_reviews(self) -> None:
        """Show each outstanding decision once per opening and keep its ID pinned."""
        for key, edge in self.reviews.items():
            if key in self.announced:
                continue
            body = Text(f"{key}  {edge['source']} → {edge['target']}", style="bold")
            body.append(f"  ·  {edge.get('job') or edge['proposal']}\n", style="dim")
            body.append(edge.get("hypothesis") or edge["reason"], style="default")
            body.append(
                f"\n请告诉 A 选择、暂缓或拒绝 {key}。查看详情: /pending", style="yellow"
            )
            self.console.print(
                Panel(
                    body,
                    title="WARNING · 需要你决定 · 待审批路径",
                    border_style="yellow",
                )
            )
            self.announced.add(key)
        for level, color in _LEVELS.items():
            changed = [
                f"{key} · {notice.message}"
                for key, notice in self.waits.items()
                if notice.level == level and self.shown.get(key) != notice
            ]
            if not changed:
                continue
            self.console.print(
                Panel(
                    Text("\n\n".join(changed)),
                    title=f"{level} · /pending",
                    border_style=color,
                )
            )
        self.shown = self.waits.copy()

    def progress(self, kind: str, text: str) -> None:
        if kind == "tool":
            self.calls += 1
            self.tools.append(" ".join(text.split())[:120])
        elif kind == "text":
            self.raw += text

    def _activity(self) -> Group:
        words = preview(self.raw)
        label = "Replying" if words else "Working" if self.tools else "Thinking"
        elapsed = time.monotonic() - self.started
        self.spinner.update(
            text=Text(f"A  {label}  {elapsed:.0f}s  ·  Tools: {self.calls}")
        )
        return Group(
            self.spinner,
            Text(words[-1600:]),
            Text(
                f"A: {self.model}  ·  {self.credits}  ·  {self.status}"
                "  ·  Esc: interrupt A  ·  Enter: replace",
                style="dim",
            ),
            _draft(*self.draft),
        )

    def thinking(self) -> Live:
        """Redraw at a fixed rate instead of repainting on every token."""
        self.started = time.monotonic()
        self.raw = ""
        self.tools.clear()
        self.calls = 0
        return Live(
            console=self.console,
            get_renderable=self._activity,
            refresh_per_second=6,
            transient=True,
            redirect_stdout=False,
            redirect_stderr=False,
        )

    def reply(self, text: str) -> None:
        self.console.print(Text("A", style="bold cyan"))
        self.console.print(Markdown(text, hyperlinks=False))

    def restore(self, turns: list[tuple[str, str]]) -> None:
        if not turns:
            return
        self.console.rule("Recent conversation with A", style="dim")
        for user, reply in turns:
            self.console.print(Text("❯ " + user, style="bold"))
            self.reply(reply)
        self.console.rule("Resumed", style="dim")

    def prompt(
        self, buffer: str, *, confirming: bool, pending: int, cursor: int | None = None
    ) -> Group:
        mode = "confirm y/n" if confirming else "ready  ·  Ctrl+J: newline"
        fields = [f"A: {mode}  ·  {self.model}", self.credits, self.status, self.graph]
        if pending:
            fields.append(f"{pending} notifications")
        if self.context:
            fields.append(self.context)
        details = Text()
        if self.tools:
            fields.insert(1, f"Tools: {self.calls} · Ctrl+T")
            if self.expanded:
                details = Text(
                    "\n".join(f"  > {name}" for name in self.tools), style="dim"
                )
        line = _draft(buffer, len(buffer) if cursor is None else cursor)
        bar = Text("  ·  ".join(fields), style="dim")
        if self.reviews:
            ids = ", ".join(list(self.reviews)[:4])
            bar.append(
                f"  ·  WARNING 待审批 ({len(self.reviews)}): {ids}  /pending",
                style="bold yellow",
            )
        for level, color in _LEVELS.items():
            keys = [key for key, notice in self.waits.items() if notice.level == level]
            if keys:
                bar.append(
                    f"  ·  {level} ({len(keys)}): {', '.join(keys[:4])}",
                    style=f"bold {color}",
                )
        if self.waits:
            bar.append("  /pending")
        return Group(*([details] if details else []), line, bar)

    def input_frame(self) -> Live:
        """Keep the prompt out of scrollback when the user submits a line."""
        return Live(
            console=self.console,
            auto_refresh=False,
            transient=True,
            redirect_stdout=False,
            redirect_stderr=False,
        )
