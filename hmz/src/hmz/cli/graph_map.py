"""A research map drawn from one status snapshot, without loading chat history."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from rich.console import Console, Group
from rich.text import Text
from rich.tree import Tree

from hmz.cli.graph_views import (
    budget_label,
    code_links,
    lease_lines,
    proposals,
    run_label,
)

type Row = dict[str, Any]

_DETAIL_LIMIT = 110
_RECENT_JOBS = 4
_STATES = {
    "verified": ("✓", "green"),
    "published": ("◆", "bold green"),
    "work": ("●", "cyan"),
    "verify": ("●", "cyan"),
    "waiting": ("?", "yellow"),
    "failed": ("✗", "red"),
    "cancelled": ("-", "yellow"),
    "rejected": ("×", "red"),
    "selected": ("→", "cyan"),
    "deferred": ("◇", "yellow"),
}


def _short(value: str) -> str:
    line = " ".join(value.split())
    return line[: _DETAIL_LIMIT - 1] + "…" if len(line) > _DETAIL_LIMIT else line


def _visit(key: str, visit: Row, state: Row, jobs: list[str]) -> Text:
    status = visit["status"]
    symbol, color = _STATES.get(status, ("○", "default"))
    label = Text(f"{symbol} {key} ", style="bold")
    label.stylize(color)
    label.append(visit["node"])
    label.append(f"  [{status}]", style=color)
    if visit.get("held"):
        label.append(f"  paused by {visit['held']}", style="yellow")
    if visit.get("storage") == "archived":
        label.append("  archived", style="dim")
    if visit.get("after"):
        label.append(f"  after {visit['after']}", style="dim")
    if visit.get("goal"):
        label.append("\n  " + _short(visit["goal"]), style="dim")
    source = visit.get("from_job")
    if source:
        parent = state["jobs"][source]
        label.append(
            f"\n  Code from {parent['visit']}/{source} [{parent['status']}]",
            style="magenta",
        )
    elif visit.get("base"):
        label.append(f"\n  Shared base {visit['base'][:12]}", style="dim")
    if visit.get("candidate"):
        label.append(f"\n  Candidate {visit['candidate'][:12]}", style="dim")
    if jobs:
        label.append(f"\n  Jobs ({len(jobs)})  ", style="dim")
        recent = jobs[-_RECENT_JOBS:]
        running = [
            jid
            for jid in jobs[:-_RECENT_JOBS]
            if state["jobs"][jid]["status"] == "running"
        ]
        if len(jobs) > len(recent) + len(running):
            label.append("…  ", style="dim")
        for jid in running + recent:
            job = state["jobs"][jid]
            outcome = f" / {job['outcome']}" if job.get("outcome") else ""
            label.append(
                f"{jid} {job['role']} {job['status']}{outcome}  ",
                style=_STATES.get(job["status"], ("", "cyan"))[1],
            )
    return label


def _edge(key: str, edge: Row) -> Text:
    decision = edge["decision"]
    symbol, color = _STATES[decision]
    label = Text(f"{symbol} {key} -> {edge['target']} [{decision}]", style=color)
    if edge.get("proposal"):
        label.append(f"  from {edge.get('job', 'B')}", style="dim")
    if edge.get("origin"):
        label.append(f"  origin {edge['origin']}", style="magenta")
    if edge.get("reason"):
        label.append("\n  " + _short(edge["reason"]), style="dim")
    return label


def _overview(state: Row) -> tuple[Text, Text, Text]:
    run, visits, edges = state["run"], state["visits"], state["edges"]
    header = Text(f"Graph r{state['revision']}", style="bold cyan")
    if state["paused"]:
        header.append("  PAUSED", style="bold yellow")
    mode = run_label(run)
    header.append("  ·  B ")
    if run:
        header.append(f"{run['run']} ")
    header.append("budget limit reached" if mode == "limit" else mode)
    if run:
        header.append(f"  ·  {budget_label(run)}")
    title = Text(f"Visits {len(visits)}  ·  Paths {len(edges)}", style="bold")
    active = sum(job["status"] == "running" for job in state["jobs"].values())
    title.append(f"  ·  Running jobs {active}")
    pending = list(proposals(state))
    pending.extend(k for k, q in state["questions"].items() if q["route"] == "user")
    notes = Text()
    if pending:
        notes.append(
            "Approval / reply needed: " + ", ".join(pending) + "  ·  /pending\n",
            "bold yellow",
        )
    for field in ("summary", "checkpoint"):
        if run.get(field):
            notes.append(f"{field}: {run[field]}\n")
    if (
        error := run.get("error")
        or run.get("finalization_error")
        or run.get("last", {}).get("error")
    ):
        notes.append("! B: " + _short(error) + "\n", "red")
    notes.rstrip()
    return header, title, notes


def _branches(state: Row) -> dict[str, list[str]]:
    children: dict[str, list[str]] = defaultdict(list)
    visits, edges = state["visits"], state["edges"]
    for vid, visit in visits.items():
        children[visit.get("via") or ""].append(vid)
    for eid, edge in edges.items():
        children[edge["source"]].append(eid)
    return children


def diagram(state: Row, width: int) -> Group:
    """Traverse visits and paths separately, including edge-to-edge forks."""
    header, title, notes = _overview(state)
    for line in lease_lines(state):
        notes.append("\n" if notes else "")
        notes.append(line, "cyan")
    visits, edges = state["visits"], state["edges"]
    children = _branches(state)
    links = code_links(state)
    jobs: dict[str, list[str]] = defaultdict(list)
    for jid, job in state["jobs"].items():
        jobs[job["visit"]].append(jid)
    tasks: dict[str, list[Text]] = defaultdict(list)
    for tid, item in state["queue"].items():
        status = item["status"]
        if status in {"failed", "interrupted", "queued"}:
            detail = (
                item.get("waiting_for") or item.get("summary") or item.get("task", "")
            )
            tasks[item["visit"]].append(
                Text(
                    f"{tid} {item['op']} [{status}]  {_short(detail)}",
                    style="red" if status == "failed" else "yellow",
                )
            )
    root = Tree(title, guide_style="dim cyan")
    depth_limit = max(2, (width - 32) // 4)
    stack = [(root, key, 1) for key in reversed(children[""])]
    while stack:
        parent, key, depth = stack.pop()
        if depth > depth_limit:
            source = visits[key]["via"] if key in visits else edges[key]["source"]
            parent = root.add(Text(f"Continued from {source}", style="dim"))
            depth = 2
        if key in visits:
            branch = parent.add(_visit(key, visits[key], state, jobs[key]))
            for link in links.get(key, []):
                branch.add(Text(link, style="magenta"))
            for task in tasks[key]:
                branch.add(task)
        else:
            branch = parent.add(_edge(key, edges[key]))
        stack.extend((branch, child, depth + 1) for child in reversed(children[key]))
    if not visits:
        root.add(Text("No visits yet.", style="dim"))
    return Group(header, notes, root) if notes else Group(header, root)


class Browser:
    """Browse a snapshot by stable IDs, keeping the selection at each level."""

    def __init__(self, state: Row) -> None:
        self.path: list[str] = []
        self.selected = ""
        self.offset = 0
        self.page_size = 1
        self.refresh(state)

    def refresh(self, state: Row) -> None:
        previous = self.path.copy(), self.selected
        offset = self.offset
        self.state = state
        self.leases = lease_lines(state)
        self.header, self.title, self.notes = _overview(state)
        self.children = _branches(state)
        self.links = code_links(state)
        for jid, job in state["jobs"].items():
            self.children[job["visit"]].append(jid)
        for tid, task in state["queue"].items():
            if task["status"] in {"queued", "interrupted", "failed"}:
                self.children[task["visit"]].append(tid)
        while (
            self.path
            and self.path[-1]
            not in self.children[self.path[-2] if len(self.path) > 1 else ""]
        ):
            self.path.pop()
        self._select(self.selected)
        if previous == (self.path, self.selected):
            self.offset = offset

    def _select(self, key: str = "") -> None:
        self.items = self.children[self.path[-1] if self.path else ""]
        self.selected = key if key in self.items else next(iter(self.items), "")
        self.offset = 0

    def navigate(self, key: str) -> bool:
        """Return false when the user wants to leave the alternate screen."""
        if key in {"q", "eof"}:
            return False
        if key in {"escape", "[D", "OD", "h", "\x7f", "\b"}:
            if not self.path:
                return False
            self._select(self.path.pop())
        elif key in {"enter", "[C", "OC", "l"} and self.selected:
            self.path.append(self.selected)
            self._select()
        elif key in {"[A", "OA", "k", "[B", "OB", "j"}:
            delta = -1 if key in {"[A", "OA", "k"} else 1
            if self.items:
                index = self.items.index(self.selected) + delta
                self._select(self.items[max(0, min(index, len(self.items) - 1))])
            else:
                self.offset = max(0, self.offset + delta)
        elif key in {"[5~", "[6~"}:
            delta = self.page_size if key == "[6~" else -self.page_size
            self.offset = max(0, self.offset + delta)
        return True

    def _label(self, key: str) -> Text:
        if key in self.state["visits"]:
            row = self.state["visits"][key]
            name = row["node"]
        elif key in self.state["edges"]:
            row = self.state["edges"][key]
            name = row["target"]
        elif key in self.state["jobs"]:
            row = self.state["jobs"][key]
            name = row["role"]
        else:
            row = self.state["queue"][key]
            name = row["op"]
        status = row.get("decision") or row["status"]
        symbol, color = _STATES.get(status, ("○", "default"))
        outcome = f" / {row['outcome']}" if row.get("outcome") else ""
        label = Text(f"{symbol} {key} [{status}{outcome}] ", style=color)
        label.append(" ".join(name.split()), style="bold")
        return label

    def _section(self, key: str) -> str:
        if key in self.state["edges"]:
            return "Paths"
        if key in self.state["jobs"]:
            return "Jobs"
        if key in self.state["queue"]:
            return "Assignments"
        return "Visits"

    def _rows(
        self, parent: str, start: int, count: int, *, preview: bool
    ) -> list[Text]:
        items = self.children[parent]
        totals = Counter(map(self._section, items))
        lines: list[Text] = []
        previous = ""
        for index in range(start, min(start + count, len(items))):
            item = items[index]
            section = self._section(item)
            if parent and section != previous:
                heading = f"{section} ({totals[section]}) · {parent}"
                lines.append(Text(heading, "bold cyan"))
            previous = section
            last = index + 1 == len(items) or self._section(items[index + 1]) != section
            chosen = not preview and item == self.selected
            label = Text("❯ " if chosen else "  ")
            if parent:
                label.append("└─ " if last else "├─ ", "dim cyan")
            label.append_text(self._label(item))
            if chosen:
                label.stylize("reverse")
            lines.append(label)
        return lines

    def _details(self, key: str) -> Text:
        details = self._label(key)
        for line in self._rows(key, 0, len(self.children[key]), preview=True):
            details.append("\n")
            details.append_text(line)
        if key in self.state["visits"]:
            row = self.state["visits"][key]
            for link in self.links.get(key, []):
                details.append("\n" + link, "magenta")
            fields = (
                "goal",
                "held",
                "storage",
                "after",
                "from_job",
                "inputs",
                "base",
                "candidate",
            )
        elif key in self.state["edges"]:
            row = self.state["edges"][key]
            fields = (
                "hypothesis",
                "reason",
                "job",
                "proposal",
                "origin",
                "source_events",
                "parent_jobs",
                "mechanism",
                "falsification",
            )
        elif key in self.state["jobs"]:
            row = self.state["jobs"][key]
            for line in lease_lines({"jobs": {key: row}}):
                details.append("\n" + line, "bold cyan")
            if row.get("device_leases") == []:
                details.append("\nNo device held or requested", "dim")
            fields = ("reason", "checkpoint", "devices", "candidate")
            for field, title in (
                ("report", "Self-reported"),
                ("measurement", "Verification report"),
            ):
                if row.get(field):
                    report = json.loads(row[field])
                    details.append(f"\n{title}", "bold yellow")
                    for name in (
                        "finding",
                        "protocol",
                        "evidence",
                        "metrics",
                        "skills",
                        "build",
                        "samples",
                        "assessment",
                        "contributions",
                    ):
                        if report.get(name):
                            details.append(f"\n{name.title()}: ", "cyan")
                            details.append(str(report[name]))
            task = self.state["queue"].get(row.get("assignment"), {})
            row = {**row, "task": task.get("task")}
            fields += ("task",)
        else:
            row = self.state["queue"][key]
            fields = ("summary", "waiting_for", "task")
        for name in fields:
            if row.get(name):
                details.append(f"\n{name.replace('_', ' ').title()}: ", "cyan")
                details.append(str(row[name]))
        return details

    def frame(self, console: Console) -> Group:
        """Fit the current level and a paged preview to the terminal."""
        width, height = console.size
        trail = " / ".join(self.path or ["Roots"])
        if len(trail) > max(8, width - 20):
            trail = "… / " + trail[-max(8, width - 24) :].partition(" / ")[2]
        crumb = Text("Graph / " + trail, "bold cyan")
        index = self.items.index(self.selected) if self.items else 0
        if self.items:
            crumb.append(f"   {index + 1}/{len(self.items)}", "dim")
        lines = [self.header.copy(), self.title.copy(), crumb]
        limit = min(4, max(0, height - 12))
        if limit and self.leases:
            lines.extend(
                Text(line, "yellow" if "· waiting " in line else "cyan")
                for line in self.leases[:limit]
            )
            if len(self.leases) > limit:
                lines[1].append(f"  ·  +{len(self.leases) - limit} more leases")
        if self.notes:
            lines.append(Text(" ".join(self.notes.plain.split()), "yellow"))
        if self.items:
            parent = self.path[-1] if self.path else ""
            headings = (
                len({self._section(item) for item in self.items}) if parent else 0
            )
            space = height - len(lines) - 2
            count = min(
                len(self.items), max(1, min(space - 3, space * 2 // 3) - headings)
            )
            start = min(max(0, index - count // 2), len(self.items) - count)
            lines.extend(self._rows(parent, start, count, preview=False))
        key = self.selected or (self.path[-1] if self.path else "")
        detail = self._details(key) if key else Text("No visits yet.", "dim")
        wrapped = detail.wrap(console, max(1, width))
        self.page_size = max(1, height - len(lines) - 2)
        self.offset = min(self.offset, max(0, len(wrapped) - self.page_size))
        end = min(self.offset + self.page_size, len(wrapped))
        divider = f"─ Details {self.offset + 1}-{end}/{len(wrapped)} "
        lines.append(Text(divider.ljust(width, "─"), "dim"))
        lines.extend(wrapped[self.offset : end])
        lines.extend(Text() for _ in range(height - len(lines) - 1))
        escape = "Esc Back" if self.path else "Esc Exit"
        movement = "↑↓ Select  Enter Open" if self.items else "↑↓ Scroll"
        lines.append(
            Text(
                f"{movement}  {escape}  q Exit  PgUp/Dn Details  r Refresh",
                "bold cyan",
            )
        )
        for line in lines:
            line.truncate(width, overflow="ellipsis")
        return Group(*lines)
