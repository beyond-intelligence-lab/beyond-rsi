"""Graph console accounting and event delivery."""

import heapq
import json
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console as RichConsole

from hmz.cli.graph_console import Console, InputLine, Row, enqueue, estimate, remember
from hmz.cli.graph_map import Browser, diagram
from hmz.cli.graph_terminal import Terminal, preview, recent
from hmz.cli.graph_views import receipt, render


def test_prompt_distinguishes_active_models_and_default_effort() -> None:
    with patch("hmz.cli.graph_terminal.parted") as parse:
        parse.side_effect = [("org/model:8b", ""), ("other", "high")]
        terminal = Terminal("demo", "cli@account/org/model:8b")
        parse.assert_called_once_with("org/model:8b")
        terminal.console = RichConsole(width=200)
        state: Row = {
            "paused": False,
            "jobs": {},
            "queue": {},
            "questions": {},
            "edges": {},
            "visits": {},
            "run": {
                "status": "running",
                "agent": "cli/other:high",
                "limit": "continuous",
            },
        }
        terminal.update(state)
        with terminal.console.capture() as output:
            terminal.console.print(terminal.prompt("", confirming=False, pending=0))
        assert "model: org/model:8b · effort: default" in output.get()
        assert "B: running (model: other · effort: high)" in output.get()
        state["run"]["status"] = "done"
        terminal.update(state)
        assert "other" not in terminal.status


def test_escape_discards_late_actions_only_from_the_foreground(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    call.client.call.return_value = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 1,
        "questions": {},
        "paused": False,
        "run": {},
        "visits": {},
        "jobs": {},
        "queue": {},
        "edges": {},
    }
    stopped = Event()

    def stop(workspace: str, slot: str) -> None:
        stopped.set()

    call.client.chats.stop.side_effect = stop

    def reply(*args: Any, **kwargs: Any) -> tuple[str, str]:
        kwargs["opened"](args[4], "repo", "chat:front")
        assert stopped.wait(2)
        return '{"text":"late","actions":[{"op":"pause","params":{}}]}', args[4]

    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch("hmz.cli.graph_console.converse", side_effect=reply),
    ):
        console = Console(call)
        console.sessions.update({console.front: "existing", console.back: "report"})
        console.keyboard = MagicMock(submit=False)
        console.keyboard.read.return_value = "escape"
        console.input_line.text = "draft"
        console.line("slow")
        call.client.chats.stop.assert_called_once_with("repo", "chat:front")
        assert not console.actions
        assert console.sessions == {console.front: "existing", console.back: "report"}
        assert console.input_line.text == "draft"


def test_cursor_edits_across_lines_and_restores_with_draft() -> None:
    line = InputLine(["old"])
    for char in "甲\n丙\x1bOD\x1b[D\x1b[A\x1b[B乙\x1bOC丁\x7f":
        line.edit(char)
    assert line.text == "甲乙\n丙"
    assert line.cursor == 3
    for char in "\x1b[D" * 8 + "\x7f首" + "\x1b[C" * 8 + "尾":
        line.edit(char)
    assert line.submit() == "首甲乙\n丙尾"
    assert line.cursor == 0


def test_delete_removes_next_character_or_line_break_without_moving() -> None:
    line = InputLine()
    for char in "甲乙\n丙\x1b[3~" + "\x1b[D" * 3 + "\x1b[3~" * 2:
        line.edit(char)
    assert line.text == "甲丙"
    assert line.cursor == 1


def test_input_history_stops_at_eight_and_restores_the_draft() -> None:
    line = InputLine(f"命令 {number}" for number in range(8))

    def type_keys(keys: str) -> str:
        for char in keys:
            line.edit(char)
        return line.text

    up, down = "\x1b[A", "\x1b[B"
    assert type_keys(up) == "命令 7"
    assert type_keys(down) == ""
    for number in (8, 9):
        type_keys(f"命令 {number}")
        line.submit()
    type_keys("  ")
    line.submit()
    draft = "  未提交的输入 "
    assert type_keys(draft + down) == draft
    assert type_keys(up) == "命令 9"
    assert type_keys(up * 8) == "命令 2"
    assert type_keys(down * 7) == "命令 9"
    assert type_keys(down * 2) == draft
    assert type_keys("\x1bOA\x7fX\x1bOB") == draft
    assert type_keys(up) == "命令 9"
    type_keys("\x7fX")
    assert line.submit() == "命令 X"
    assert type_keys(up) == "命令 X"
    assert type_keys(down) == ""


@pytest.mark.parametrize(
    "choice", ["y", " Y ", "YeS", "是", "确认", "n", "N", "NO", "否", "取消"]
)
def test_confirmation_only_accepts_whole_answers(tmp_path: Path, choice: str) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    call.client.call.return_value = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 10,
        "questions": {},
    }
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch("hmz.cli.graph_console.native", return_value=True),
        patch("hmz.cli.graph_console.converse") as converse,
    ):
        console = Console(call)
        console.actions = [{"op": "pause", "params": {}}]
        call.client.call.reset_mock()
        for invalid in ("", "yes please", "not now", "y/n"):
            console.line(invalid)
            assert console.actions
            call.client.call.assert_not_called()
        console.line(choice)
        assert not console.actions
        if choice in {"y", " Y ", "YeS", "是", "确认"}:
            call.client.call.assert_called_once_with("graph.pause", {"graph": "demo"})
        else:
            call.client.call.assert_not_called()
        converse.assert_not_called()


def test_guide_requires_fresh_approval_after_limit(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    run: Row = {"run": "R13", "status": "running", "steps": 4, "limit": "5"}
    state: Row = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 10,
        "paused": False,
        "run": run,
        "jobs": {},
        "queue": {},
        "visits": {},
        "questions": {},
        "edges": {},
    }
    call.client.call.return_value = state
    answer = '{"actions":[{"op":"steer","params":{"message":"keep going"}}]}'
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch("hmz.cli.graph_console.converse", return_value=(answer, "chat")),
        patch("hmz.cli.graph_console.snapshots", return_value={}),
        patch("hmz.cli.graph_console.native", return_value=True),
    ):
        console = Console(call)
        console.line("guide B")
        assert console.actions[0]["op"] == "steer"
        run.update(status="limit", steps=5)
        call.client.call.reset_mock()
        console.line("yes")
        call.client.call.assert_called_once_with("graph.status", {"graph": "demo"})
        assert console.actions == [
            {"op": "explore", "params": {"message": "keep going", "steps": 100}}
        ]
        console.line("no")
        console.line("continue for 12 planning decisions")
        assert console.actions[0]["params"]["steps"] == 12
        call.client.call.side_effect = [state, {"run": "R14", "status": "running"}]
        console.line("yes")
        call.client.call.assert_called_with(
            "graph.explore",
            {
                "graph": "demo",
                "agent": call.agent,
                "message": "keep going",
                "steps": 12,
            },
        )
        assert not console.actions


def test_continuous_budget_confirmation_and_stop_are_run_scoped(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    state: Row = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 1,
        "paused": False,
        "run": {},
        "jobs": {},
        "queue": {},
        "visits": {},
        "questions": {},
        "edges": {},
    }
    call.client.call.return_value = state
    params = {
        "message": "continue",
        "continuous": True,
        "max_seconds": 60,
        "max_tokens": 500,
    }
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch("hmz.cli.graph_console.converse") as ask,
        patch("hmz.cli.graph_console.snapshots", return_value={}),
        patch("hmz.cli.graph_console.native", return_value=True),
    ):
        console = Console(call)
        ask.return_value = (
            json.dumps({"actions": [{"op": "explore", "params": params}]}),
            "a",
        )
        console.line("continue without a decision limit for 60 seconds and 500 tokens")
        assert console.actions == [{"op": "explore", "params": params}]
        console.line("yes")
        call.client.call.assert_called_with(
            "graph.explore", {"graph": "demo", "agent": call.agent, **params}
        )
        state["run"] = {
            "run": "R2",
            "status": "running",
            "limit": "continuous",
            "steps": 300,
        }
        ask.return_value = ('{"actions":[{"op":"stop"}]}', "a")
        console.line("stop")
        assert console.actions == [{"op": "stop", "params": {}}]
        state["run"]["run"] = "R3"
        call.client.call.reset_mock()
        console.line("yes")
        call.client.call.assert_called_once_with("graph.status", {"graph": "demo"})
        assert not console.actions


def test_replaced_run_and_original_error_history(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    call.client.call.return_value = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 10,
        "questions": {},
    }
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes") as writes,
    ):
        console = Console(call)
        console.guided_run = "R13"
        console.actions = [{"op": "steer", "params": {"message": "old goal"}}]
        call.client.call.return_value = {
            "run": {"run": "R14", "status": "running", "steps": 1, "limit": "10"}
        }
        console.line("yes")
        assert not console.actions
        assert console.state["errors"][-1]["op"] == "steer"
        assert console.state["errors"][-1]["run"] == "R14"
        console.actions = [{"op": "steer", "params": {"message": "old goal"}}]
        call.client.call.return_value = {"run": {"run": "R14", "status": "draining"}}
        console.line("yes")
        assert not console.actions
        assert "/pending" in console.state["errors"][-1]["message"]
        for i in range(21):
            call.client.call.side_effect = ValueError(f"failure {i}\n原始信息")
            console.line("/graph")
        errors = json.loads(writes.call_args.args[1])["errors"]
        assert len(errors) == 20
        assert errors[0]["message"] == "failure 1\n原始信息"
        assert errors[-1]["message"] == "failure 20\n原始信息"


def test_restore_only_displays_foreground_prose(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test")
    call.client.call.return_value = {
        "agent": call.agent,
        "repo": "demo",
        "questions": {},
        "revision": 2,
    }
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
    ):
        console = Console(call)
    console.sessions.update({console.front: "front", console.back: "background"})
    terminal = MagicMock()
    console.terminal = terminal
    actions = [
        {
            "category": "turn",
            "args": {"prompt": "Graph console A. private\nUser: 你好\n第二行"},
        },
        {"category": "tool", "args": {"text": "hidden"}},
        {
            "category": "message",
            "args": {"text": '{"text":"**你好**","actions":[{"op":"pause"}]}'},
        },
    ]
    call.client.chats.get.return_value.said = {
        "sessions": [{"backend": "copilot-rsi", "ident": "main"}],
        "trace": [
            {"key": "copilot-rsi:child", "actions": actions},
            {"key": "copilot-rsi:main", "actions": actions},
        ],
    }
    call.client.call.reset_mock()
    console.restore()
    call.client.chats.get.assert_called_once_with("front", trace=True)
    terminal.restore.assert_called_once_with([("你好\n第二行", "**你好**")])
    for char in "草稿\x1b[A":
        console.input_line.edit(char)
    assert console.input_line.text == "你好\n第二行"
    for char in "\x1b[B":
        console.input_line.edit(char)
    assert console.input_line.text == "草稿"
    assert not console.actions
    call.client.call.assert_not_called()
    call.client.chats.get.side_effect = ValueError("missing")
    console.restore()
    terminal.console.print.assert_called_once()


def test_restore_only_complete_local_pairs() -> None:
    assert recent(
        {},
        [
            "User: old",
            "User: test",
            'A: {"text":"ok"}',
            "User: new",
            'A: {"text":"incomplete',
        ],
    ) == [("test", "ok")]


def test_map_separates_failed_assignment_from_verified_visit_and_review() -> None:
    state: Row = {
        "revision": 22,
        "paused": False,
        "run": {"run": "R13", "status": "limit", "steps": 5, "limit": "5"},
        "visits": {"V1": {"node": "baseline", "status": "verified"}},
        "edges": {
            "E1": {
                "source": "V1",
                "target": "profile",
                "proposal": "B",
                "decision": "deferred",
            }
        },
        "queue": {
            "T15": {
                "visit": "V1",
                "op": "work",
                "status": "failed",
                "summary": "Visit sealed.",
            }
        },
        "jobs": {},
        "questions": {},
    }
    console = RichConsole(width=80)
    with console.capture() as capture:
        console.print(diagram(state, console.width))
    output = capture.get()
    assert "5/5 steps" in output
    assert "E1  ·  /pending" in output
    assert "V1 baseline  [verified]" in output
    assert "T15 work [failed]  Visit sealed." in output
    assert "E1 -> profile [deferred]" in output


def test_narrow_map_preserves_forks_and_separate_code_source() -> None:
    state: Row = {
        "revision": 10,
        "paused": False,
        "run": {},
        "queue": {},
        "questions": {},
        "visits": {
            "V1": {"node": "root", "status": "verified"},
            "V2": {"node": "trial", "status": "open", "via": "E2", "from_job": "J1"},
        },
        "jobs": {"J1": {"visit": "V1", "role": "verify", "status": "verified"}},
        "edges": {
            "E1": {"source": "V1", "target": "branch", "decision": "selected"},
            "E2": {"source": "E1", "target": "trial", "decision": "selected"},
            "E3": {"source": "V1", "target": "skip", "decision": "rejected"},
        },
    }
    console = RichConsole(width=40)
    with console.capture() as capture:
        console.print(diagram(state, console.width))
    output = capture.get()
    assert "Continued from E1" in output
    assert output.index("E2 -> trial") < output.index("V2 trial")
    assert "Code from V1/J1" in output
    assert "E3 -> skip [rejected]" in output

    browser = Browser(state)
    for key in ("enter", "[C", "enter", "enter"):
        assert browser.navigate(key)
    with console.capture() as capture:
        console.print(browser.frame(console))
    assert "From Job: J1" in capture.get()
    for key in ("escape", "[D", "escape", "[B"):
        assert browser.navigate(key)
    assert browser.selected == "E3"
    browser.refresh({**state, "edges": dict(reversed(state["edges"].items()))})
    assert browser.selected == "E3"
    assert browser.navigate("escape")
    assert browser.selected == "V1"
    assert not browser.navigate("escape")


def test_browser_groups_paths_and_jobs_without_selectable_headings() -> None:
    state: Row = {
        "revision": 1,
        "paused": False,
        "run": {},
        "questions": {},
        "visits": {"V1": {"node": "engine", "status": "work"}},
        "edges": {"E1": {"source": "V1", "target": "decode", "decision": "selected"}},
        "jobs": {
            jid: {"visit": "V1", "role": "work", "status": "worked"}
            for jid in ("J1", "J7", "J16")
        },
        "queue": {"T3": {"visit": "V1", "op": "verify", "status": "queued"}},
    }
    browser = Browser(state)
    console = RichConsole(width=72, height=28)
    for key in ("", "enter"):
        if key:
            browser.navigate(key)
        with console.capture() as capture:
            console.print(browser.frame(console))
        text = capture.get()
        labels = [
            "Paths (1) · V1",
            "E1",
            "Jobs (3) · V1",
            "J1 ",
            "J7",
            "J16",
            "Assignments (1) · V1",
            "T3",
        ]
        positions = [text.index(label) for label in labels]
        assert positions == sorted(positions)
    for expected in ("J1", "J7", "J16", "T3"):
        browser.navigate("[B")
        assert browser.selected == expected
    browser.navigate("[A")
    small = RichConsole(width=38, height=12)
    with small.capture() as capture:
        small.print(browser.frame(small))
    visible = capture.get().split("─ Details")[0]
    assert "Jobs (3) · V1" in visible
    assert "J16" in visible


def test_browser_shows_command_lease_handoff_without_revision_change() -> None:
    device = "exclusive:remote:byron"
    held = {"devices": device, "state": "held", "elapsed_seconds": 81}
    waiting = {
        "devices": device,
        "state": "waiting",
        "elapsed_seconds": 32,
        "waiting_for": "remote:byron held by demo/J1/C1",
    }
    job = {"visit": "V1", "status": "running", "role": "work", "devices": "on-demand"}
    state: Row = {
        "revision": 9,
        "paused": False,
        "run": {},
        "questions": {},
        "edges": {},
        "queue": {},
        "visits": {"V1": {"node": "engine", "status": "work"}},
        "jobs": {
            "J1": {**job, "device_leases": [held]},
            "J2": {**job, "device_leases": [waiting]},
        },
    }
    browser = Browser(state)
    console = RichConsole(width=90, height=22)
    with console.capture() as capture:
        console.print(browser.frame(console))
    assert "J1 · V1 · held 1m21s · exclusive:remote:byron" in capture.get()
    assert "J2 · V1 · waiting 32s" in capture.get()
    assert "held by demo/J1/C1" in render("/graph", state, [])
    state["jobs"] = {
        "J1": {**job, "device_leases": []},
        "J2": {**job, "device_leases": [held]},
    }
    browser.refresh(state)
    with console.capture() as capture:
        console.print(browser.frame(console))
    assert "J2 · V1 · held" in capture.get()
    assert "J1 · V1 · held" not in capture.get()
    assert "waiting 32s" not in capture.get()
    state["jobs"] = {"J1": job}
    assert "lease unknown" in render("/graph", state, [])


def test_browser_pages_job_evidence_and_handles_removed_queue_entry() -> None:
    state: Row = {
        "revision": 1,
        "paused": False,
        "run": {},
        "questions": {},
        "edges": {},
        "visits": {"V1": {"node": "baseline", "status": "worked"}},
        "queue": {"T2": {"visit": "V1", "op": "work", "status": "queued"}},
        "jobs": {
            "J1": {
                "visit": "V1",
                "role": "work",
                "status": "worked",
                "report": json.dumps(
                    {"finding": "example", "evidence": "line\n" * 12 + "last sample"}
                ),
            }
        },
    }
    browser = Browser(state)
    console = RichConsole(width=60, height=14)
    browser.navigate("enter")
    browser.navigate("enter")

    def render_job() -> str:
        with console.capture() as capture:
            console.print(browser.frame(console))
        return capture.get()

    first = render_job()
    assert "↑↓ Scroll" in first
    assert "J1 [worked]" in first
    browser.navigate("[B")
    second = render_job()
    assert "J1 [worked]" not in second
    assert "Self-reported" in second
    browser.refresh(state)
    assert render_job() == second
    browser.navigate("[A")
    assert render_job() == first
    browser.navigate("[6~")
    last = render_job()
    assert "last sample" in last
    browser.navigate("j")
    assert render_job() == last
    browser.navigate("[5~")
    assert render_job() == first
    browser.navigate("escape")
    browser.navigate("[B")
    browser.navigate("enter")
    browser.refresh({**state, "queue": {}})
    assert browser.selected == "J1"
    assert not browser.navigate("q")


def test_preview_never_displays_partial_actions() -> None:
    raw = '```json\n{"text":"你好\\n**A**","actions":[{"op":"pause"}]}'
    for end in range(len(raw) + 1):
        assert "你好\n**A**".startswith(preview(raw[:end]))
    assert preview(raw) == "你好\n**A**"
    assert preview('{"actions":[{"text":"hidden"}],"view":"/graph"}') == ""


def test_compaction_boundary_and_totals() -> None:
    state: Row = {"memory": [], "compactions": 0, "usage": {"foreground_input": 9000}}
    assert estimate("中a") == 2
    remember(state, "中" * 8191)
    assert state["compactions"] == 0
    remember(state, "ok")
    assert state["compactions"] == 1
    assert estimate("\n".join(state["memory"])) < 8192
    assert state["memory"][-1] == "ok"
    assert state["usage"] == {"foreground_input": 9000}
    remember(state, "User: FP32", "answer", "next", "x", "y", "z" * 30000)
    assert "User: FP32" in state["memory"]


def test_reviews_survive_delivery_and_reopening_until_decided() -> None:
    edge = {
        "source": "V1",
        "target": "profile",
        "proposal": "B",
        "decision": "deferred",
        "reason": "measure timing",
    }
    state: Row = {"paused": False, "run": {}, "jobs": {}, "edges": {"E1": edge}}
    saved: Row = {"cursor": 0, "pending": []}
    enqueue(saved, [{"seq": 1, "kind": "edge", "data": edge}], local_reviews=True)
    assert saved == {"cursor": 1, "pending": []}

    def reopen() -> Terminal:
        terminal = Terminal("demo")
        terminal.console = RichConsole(width=100)
        with terminal.console.capture() as output:
            terminal.update(state)
            terminal.announce_reviews()
            terminal.update(state)
            terminal.announce_reviews()
            terminal.console.print(terminal.prompt("", confirming=False, pending=0))
        assert output.get().count("measure timing") == 1
        assert "待审批 (1): E1" in output.get()
        return terminal

    reopen()
    terminal = reopen()
    edge["decision"] = "selected"
    state["edges"]["E2"] = {
        **edge,
        "proposal": "worker",
        "job": "J4",
        "decision": "deferred",
    }
    terminal.update(state)
    with terminal.console.capture() as changed:
        terminal.announce_reviews()
        terminal.console.print(terminal.prompt("", confirming=False, pending=0))
    assert "E1" not in changed.get()
    assert "J4" in changed.get()
    assert "待审批 (1): E2" in changed.get()


def test_compare_uses_resolved_command_allocations() -> None:
    visit = {
        "node": "sample",
        "goal": "measure",
        "base": "base",
        "candidate": "rev",
        "status": "verified",
    }
    job = {
        "role": "verify",
        "candidate": "rev",
        "status": "verified",
        "fingerprint": "profile",
        "devices": "on-demand",
        "measurement": json.dumps(
            {"protocol": "p", "evidence": "log", "metrics": {"rate": 2}}
        ),
    }
    state: Row = {
        "revision": 2,
        "visits": {"V1": visit, "V2": visit},
        "jobs": {"J1": dict(job, visit="V1"), "J2": dict(job, visit="V2")},
    }
    history = [
        {"seq": i, "kind": "finished", "data": {"job": f"J{i}", "answer": "ok"}}
        for i in (1, 2)
    ]
    first = {"devices": "exclusive:remote:west"}
    second = {"devices": "exclusive:remote:east"}
    state["jobs"]["J1"]["commands"] = json.dumps([first])
    for commands, message in (
        ([], "no unique device"),
        ([first, second], "no unique device"),
        ([second], "devices mismatch"),
        ([first, first], "Verification reports"),
        ([{"devices": "shared:remote:west"}, first], "Verification reports"),
    ):
        state["jobs"]["J2"]["commands"] = json.dumps(commands)
        assert message in render("/compare V1 V2", state, history)
    for jid, scope in (("J1", "graph"), ("J2", "op")):
        data = json.loads(state["jobs"][jid]["measurement"])
        data["samples"] = [
            {
                "shape": "T64",
                "scope": scope,
                "mask": "full",
                "mode": "replay",
                "repeats": 3,
            }
        ]
        state["jobs"][jid]["measurement"] = json.dumps(data)
    assert "sample conditions mismatch" in render("/compare V1 V2", state, history)


def test_pending_groups_severity_and_announces_transitions_only() -> None:
    state: Row = {
        "paused": False,
        "run": {},
        "edges": {},
        "jobs": {},
        "visits": {"V1": {"status": "open"}},
        "questions": {"Q1": {"visit": "V1", "route": "user", "text": "precision?"}},
        "queue": {
            "T1": {
                "visit": "V1",
                "status": "queued",
                "task": "measure",
                "waiting_for": "GPU held",
            },
            "T2": {"visit": "V2", "status": "failed", "summary": "build failed"},
        },
    }
    terminal = Terminal("demo")
    terminal.console = RichConsole(width=110, no_color=True)
    with terminal.console.capture() as first:
        terminal.update(state)
        terminal.announce_reviews()
        terminal.announce_reviews()
    for level in ("STATUS", "WARNING", "ERROR"):
        assert first.get().count(f"{level} · /pending") == 1
    assert "无需操作" in first.get()
    assert "需要你回答" in first.get()
    pending = render("/pending", state, [])
    assert "[STATUS] T1" in pending
    assert "[WARNING] user | Q1" in pending
    assert "[ERROR] T2" in pending
    state["queue"]["T2"]["job"] = "J2"
    state["jobs"]["J2"] = {"visit": "V2", "status": "failed"}
    assert "启动失败" in render("/pending", state, [])
    state["jobs"]["J2"]["chat"] = "recorded"
    assert "启动失败" not in render("/pending", state, [])
    state["queue"]["T1"]["status"] = "interrupted"
    with terminal.console.capture() as changed:
        terminal.update(state)
        terminal.announce_reviews()
    assert "ERROR · /pending" in changed.get()
    assert "T1" in changed.get()
    assert "T2" not in changed.get()
    assert "Q1" not in changed.get()


def test_waits_follow_ownership_and_nested_pauses() -> None:
    state: Row = {
        "paused": True,
        "run": {"run": "R1", "steps": 0, "limit": "100", "status": "running"},
        "edges": {},
        "jobs": {},
        "visits": {
            "V1": {"held": "V1", "status": "open"},
            "V2": {"held": "V1", "status": "waiting"},
        },
        "queue": {"T1": {"visit": "V2", "status": "queued", "task": "measure"}},
        "questions": {
            "Q1": {
                "visit": "V2",
                "route": "B",
                "decision_chat": "c",
                "text": "precision?",
            }
        },
    }
    terminal = Terminal("demo")
    terminal.console = RichConsole(width=110)
    with terminal.console.capture() as first:
        terminal.update(state)
        terminal.announce_reviews()
        terminal.announce_reviews()
    assert first.get().count("precision?") == 1
    assert "resolve" in first.get()
    assert "Graph paused" in first.get()
    assert "Graph still paused" in receipt(
        "decide", {"edge": "E1"}, chinese=False, paused=True
    )
    state["paused"] = False
    state["questions"]["Q1"]["route"] = "user"
    with terminal.console.capture() as changed:
        terminal.update(state)
        terminal.announce_reviews()
        terminal.console.print(terminal.prompt("", confirming=False, pending=0))
    assert "Your answer needed" in changed.get()
    assert "Graph paused" not in changed.get()
    assert "Q1, V1" in changed.get()
    state["questions"]["Q1"]["route"] = "closed"
    state["visits"]["V2"]["status"] = "ready"
    for v in state["visits"].values():
        del v["held"]
    pending = render("/pending", state, [])
    assert "Q1" not in pending
    assert "resource availability" in pending
    state["queue"]["T1"]["status"] = "worked"
    state["run"]["last"] = {"op": "wait"}
    assert "guide B" in render("/pending", state, [])
    state["run"].update(status="draining", target="failed", reason="invalid plans")
    assert "invalid plans" in render("/pending", state, [])
    state["run"]["status"] = "done"
    terminal.update(state)
    assert not terminal.waits
    assert render("/pending", state, []) == "Nothing pending."


def test_foreground_keeps_old_unresolved_decisions(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="copilot-rsi/test", json=False)
    state: Row = {
        "agent": call.agent,
        "repo": "demo",
        "revision": 50,
        "paused": False,
        "run": {},
        "jobs": {},
        "visits": {},
        "queue": {},
        "edges": {f"E{i}": {"decision": "selected"} for i in range(1, 24)},
        "questions": {f"Q{i}": {"route": "closed"} for i in range(1, 24)},
    }
    state["edges"]["E1"] = {
        "proposal": "B",
        "decision": "deferred",
        "target": "profile",
    }
    state["questions"]["Q1"] = {"route": "user", "visit": "V1", "text": "precision?"}
    call.client.call.return_value = state
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch(
            "hmz.cli.graph_console.converse", return_value=('{"text":"ok"}', "chat")
        ) as ask,
        patch("hmz.cli.graph_console.snapshots", return_value={}),
    ):
        Console(call).line("what needs my approval?")
    prompt = ask.call_args.args[3]
    assert "Group jobs by approach" in prompt
    assert '"E1"' in prompt
    assert "precision?" in prompt
    assert '"E2"' not in prompt
    assert '"Q2"' not in prompt


def test_priority_and_replayed_batch() -> None:
    state: Row = {"cursor": 0, "pending": []}
    events: list[Row] = [
        {"seq": 1, "kind": "finished", "data": {}},
        {"seq": 2, "kind": "failed", "data": {}},
        {"seq": 3, "kind": "question", "data": {"route": "user"}},
        {"seq": 4, "kind": "escalated", "data": {}},
    ]
    enqueue(state, events)
    enqueue(state, events)
    queue = state["pending"]
    assert [heapq.heappop(queue)[1] for _ in range(len(queue))] == [3, 4, 2, 1]


def test_idle_delivery_yields_to_foreground(tmp_path: Path) -> None:
    call = MagicMock(graph="demo", agent="other/test")
    call.client.call.return_value = {
        "agent": call.agent,
        "repo": "demo",
        "questions": {},
        "revision": 2,
    }
    with (
        patch("hmz.cli.graph_console.places.state", return_value=tmp_path),
        patch("hmz.cli.graph_console.atomic.writes"),
        patch("hmz.cli.graph_console.time.monotonic", return_value=10) as clock,
        patch("hmz.cli.graph_console.threading.Thread") as thread,
        patch("hmz.sdk.client.Client.local") as local,
        patch("hmz.cli.graph_console.converse", return_value=("abc", "")) as converse,
        patch("hmz.cli.graph_console.snapshots", return_value={}),
        patch("hmz.cli.graph_console.native", return_value=False),
        patch(
            "hmz.cli.graph_console.parallel_context",
            return_value={"running": {"J1": "V1"}},
        ),
    ):
        console = Console(call)
        call.client.call.return_value = {
            "events": [{"seq": 3, "kind": "failed", "data": {}}],
        }
        local.return_value.__enter__.return_value.call.return_value = {
            "run": {"status": "running", "last": {"op": "wait", "answer": "needs J1"}},
        }
        clock.return_value = 14.99
        console.tick(typing=False)
        clock.return_value = 15
        console.tick(typing=True)
        console.actions = [{"op": "pause"}]
        console.tick(typing=False)
        thread.assert_not_called()
        console.actions = []
        console.tick(typing=False)
        thread.return_value.start.assert_called_once()
        local.assert_not_called()
        assert all(c.args[0] != "graph.status" for c in call.client.call.call_args_list)
        worker = thread.call_args.kwargs
        worker["target"](*worker["args"])
        assert "Group jobs by approach" in converse.call_args.args[3]
        assert "needs J1" in converse.call_args.args[3]
        assert '"J1": "V1"' in converse.call_args.args[3]
        console.tick(typing=True)
        call.answers.assert_not_called()
        console.tick(typing=False)
        call.answers.assert_called_once()
        assert not console.state["pending"]
        assert console.state["usage"]["background_output"] == 1


def test_code_parent_and_proposal_parent_are_independent() -> None:
    state: Row = {
        "revision": 14,
        "paused": False,
        "run": {},
        "queue": {},
        "questions": {},
        "patches": {"count": 0, "bytes": 0, "limit": 1024},
        "visits": {
            "V1": {"node": "A", "status": "verified", "base": "main"},
            "V2": {"node": "B", "status": "open", "base": "main"},
            "V3": {
                "node": "AB",
                "via": "E2",
                "from_job": "J1",
                "base": "sha1",
                "shared": "main",
                "status": "open",
            },
        },
        "jobs": {
            "J1": {
                "visit": "V1",
                "role": "verify",
                "status": "verified",
                "candidate": "sha1",
            },
        },
        "edges": {
            "E1": {
                "source": "V2",
                "target": "experiment",
                "decision": "selected",
                "reason": "try",
            },
            "E2": {
                "source": "E1",
                "target": "AB",
                "decision": "selected",
                "reason": "adapt",
            },
        },
    }
    console = RichConsole(width=120)
    with console.capture() as capture:
        console.print(diagram(state, console.width))
    research = render("/research", state, [])
    for out in (render("/graph", state, []), research, capture.get()):
        assert "Code to V3 via J1" in out
        assert "Proposal from V2, code from V1/J1" in out
        assert "Code to V3 via J2" not in out
    assert "Review passed | published: no" in research


def test_graph_waits_separate_proposals_admission_and_command_contention() -> None:
    state: Row = {
        "revision": 7,
        "paused": False,
        "run": {},
        "questions": {},
        "queue": {
            "T1": {"visit": "V1", "status": "queued", "waiting_for": "CPU capacity"}
        },
        "visits": {"V1": {"node": "test", "status": "work"}},
        "edges": {
            "E1": {
                "source": "V1",
                "target": "later",
                "decision": "deferred",
                "reason": "needs data",
            }
        },
        "jobs": {
            "J1": {
                "visit": "V1",
                "status": "running",
                "device_leases": [
                    {
                        "devices": "exclusive:remote:phone",
                        "state": "held",
                        "elapsed_seconds": 3,
                    },
                    {
                        "devices": "shared:remote:phone",
                        "state": "waiting",
                        "elapsed_seconds": 1,
                        "waiting_for": "remote:phone held by example/J1/C1 (same job)",
                    },
                ],
            }
        },
    }
    out = render("/graph", state, [])
    assert "Deferred paths 1 | Queued assignments 1 | Running jobs 1" in out
    assert "CPU capacity" in out
    assert "1 held · 1 waiting · 1 blocked by same job" in out
    assert "held 3s" in out
    assert "waiting 1s" in out


def test_graph_renders_combination_review_and_reference_separately() -> None:
    state: Row = {
        "revision": 9,
        "paused": False,
        "run": {},
        "jobs": {},
        "edges": {},
        "queue": {},
        "questions": {},
        "visits": {
            v: {"node": v, "status": "verified", "base": "x"}
            for v in ("V1", "V2", "V3")
        },
        "lineage": [
            {
                "parent": "V1",
                "child": "V3",
                "job": "J1",
                "candidate": "sha1",
                "mode": "adapt",
                "review_job": "J3",
                "evidence": "changed",
                "result": "sha3",
            },
            {
                "parent": "V2",
                "child": "V3",
                "job": "J2",
                "candidate": "sha2",
                "mode": "reference",
            },
        ],
        "patches": {"count": 0, "bytes": 0, "limit": 1024},
    }
    for command in ("/graph", "/research"):
        view = render(command, state, [])
        assert "To V3 · adapt J1 @ sha1 [reviewed by J3]" in view
        assert "From V1 · adapt J1 @ sha1 [reviewed by J3]" in view
        assert "From V2 · reference J2 @ sha2 [context only]" in view
