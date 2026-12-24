"""Research from CLI to a real daemon, a local Git branch and stand-in agents."""

import argparse
import io
import json
import os
import select
import shutil
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from jsonschema import Draft202012Validator
from rich.console import Console as RichConsole

from hmz import cli, places
from hmz.cli import beyond
from hmz.cli.graph_console import Console, Keyboard, interact
from hmz.cli.graph_terminal import Terminal
from hmz.cli.tree import Call
from hmz.sessions.usage import ADAPTERS, CopilotUsage
from tests.integration.doubles_core import AGENT, install

pytestmark = [pytest.mark.timeout(90), pytest.mark.usefixtures("daemon")]


@pytest.mark.parametrize("account", ["", "research"])
def test_codex_credit_history_and_cached_pricing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, account: str
) -> None:
    from hmz.sessions import codex_rates

    page = b"""<h1>Standard credit rates</h1><table>
    <tr><th>Credits per 1M tokens</th><th>Input</th><th>Cached input</th><th>Output</th></tr>
    <tr><td><strong>GPT-6.2 Sol</strong></td><td>50</td><td>2.5</td><td>250</td></tr></table>"""
    connection = MagicMock()
    response = connection.return_value.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.read.side_effect = [
        page,
        page.replace(b">50<", b">100<"),
        b"<html/>",
        OSError(),
    ]
    monkeypatch.setattr(codex_rates, "HTTPSConnection", connection)
    clock = MagicMock()
    monkeypatch.setattr(codex_rates, "time", clock)
    clock.time.return_value = 1800000000
    meter = ADAPTERS["Codex"]
    delta = {
        "model": "gpt-6.2-sol",
        "tier": "default",
        "input": 10000,
        "cache_read": 20000,
        "output": 1000,
    }
    for _ in range(2):
        meter.record("job", delta, {}, compact=False)
    assert response.read.call_count == 1
    clock.time.return_value += 86400
    meter.record("job", delta, {}, compact=False)
    for _ in range(2):
        clock.time.return_value += 86400
        meter.record("job", delta, {}, compact=False)
    saved = meter.read("job")
    assert [v["nano_credits"] for v in saved["estimates"]] == [
        1_600_000_000,
        1_300_000_000,
        2_600_000_000,
    ]
    schemas = Path("prot/coganchor/schemas")
    for name, value in (
        ("session-usage", saved),
        (
            "codex-rates",
            json.loads((places.state() / "usage/codex-rates.json").read_bytes()),
        ),
    ):
        schema = json.loads((schemas / f"{name}.schema.json").read_bytes())
        Draft202012Validator.check_schema(schema)
        validator: Any = Draft202012Validator(schema)
        validator.validate(value)
    events = [
        {"kind": "explore", "at": 1800000000, "data": {"run": "R1"}},
        {
            "kind": "started",
            "data": {"job": "J1", "role": "work", "visit": "V1", "assignment": "T1"},
        },
        {"kind": "chat", "data": {"job": "J1", "chat": "worker"}},
    ]
    agent = f"codex@{account}/gpt-6.2-sol" if account else "codex/gpt-6.2-sol"
    call = MagicMock(graph="codexusage", agent=agent, json=False)
    call.client.call.side_effect = [
        {"agent": call.agent, "repo": str(tmp_path), "questions": {}, "revision": 0},
        {"events": [dict(e, seq=i) for i, e in enumerate(events, 1)]},
        {"events": []},
        {"run": {}},
    ]
    entry = {"backend": "codex", "ident": "job", "provider": account or "local"}
    other = {**entry, "ident": "other", "provider": "local" if account else "research"}
    call.client.chats.get.return_value.said = {"sessions": [entry, entry, other]}
    console = Console(call)
    terminal = MagicMock()
    console.terminal = terminal
    console.line("/usage")
    assert terminal.credits == "~5.50 Credits (stale rates)"
    text = terminal.console.print.call_args.args[0]
    for label in ("Graph total", "work", "V1", "R1"):
        assert f"{label} · ~5.50 Credits" in text
    assert "stale cache" in text
    assert "100 / 2.5 / 250 Credits per 1M tokens" in text
    assert "AIC" not in text
    assert response.read.call_count == 4


def test_graph_usage_scopes_local_billing_and_splits_reused_chats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / ".copilot"
    backend = "copilot-lab"
    monkeypatch.setattr(
        "hmz.settings.read", lambda: {"clis": {backend: {"state": [str(home)]}}}
    )
    meter = CopilotUsage()
    for ident in ("early", "late", "shared", "unrelated"):
        folder = home / "session-state" / ident
        folder.mkdir(parents=True)
        stamp = "2026-01-01T00:00:05Z" if ident == "early" else "2026-01-01T00:00:25Z"
        checkpoint = {
            "type": "session.usage_checkpoint",
            "data": {"totalNanoAiu": 900000000},
        }
        bill = {
            "type": "session.shutdown",
            "timestamp": stamp,
            "data": {
                "accountingSnapshot": {
                    "totalNanoAiu": 1250000000.0,
                    "aiCreditsStatus": "complete",
                }
            },
        }
        (folder / "events.jsonl").write_text(
            "\n".join(map(json.dumps, [checkpoint, bill, bill])) + "\n{"
        )
        meter.record(
            ident,
            {
                "totalTokens": 110,
                "inputTokens": 100,
                "outputTokens": 10,
                "cachedReadTokens": 80,
            },
            {},
            compact=False,
        )
    (home / "session-state" / "linked").symlink_to(home / "session-state" / "unrelated")
    entries = [
        {
            "backend": backend,
            "provider": "local",
            "ident": ident,
            "at": "2026-01-01T00:00:22Z" if ident == "late" else "2026-01-01T00:00:02Z",
        }
        for ident in ("early", "late", "shared")
    ]
    events: list[dict[str, Any]] = [
        {"kind": "explore", "at": 1767225600, "data": {"run": "R1"}},
        {"kind": "plan", "data": {"chat": "planner"}},
        {"kind": "ended", "at": 1767225610, "data": {}},
        {"kind": "explore", "at": 1767225620, "data": {"run": "R2"}},
        {"kind": "plan", "data": {"chat": "planner"}},
        {
            "kind": "started",
            "data": {"job": "J1", "visit": "V1", "role": "work", "assignment": "T1"},
        },
        {"kind": "chat", "data": {"job": "J1", "chat": "worker"}},
    ]
    call = MagicMock(graph="usage", agent=f"{backend}/test", json=False)
    call.client.call.side_effect = [
        {"agent": call.agent, "repo": str(tmp_path), "questions": {}, "revision": 0},
        {"events": [dict(e, seq=i) for i, e in enumerate(events, 1)]},
        {"events": []},
        {"run": {"run": "R2", "steps": 1, "limit": "5"}},
    ]
    call.client.chats.get.return_value.said = {"sessions": [*entries, entries[0]]}
    call.client.chats.get.side_effect = [
        call.client.chats.get.return_value,
        MagicMock(
            said={
                "sessions": [
                    {"backend": backend, "ident": "linked"},
                    {"backend": backend, "ident": "unrelated", "provider": "remote"},
                ]
            }
        ),
    ]
    console = Console(call)
    terminal = MagicMock()
    console.terminal = terminal
    console.line("/usage")
    assert terminal.credits == "3.75 AIC (partial)"
    text = terminal.console.print.call_args.args[0]
    assert "Graph total · 3.75 AIC (partial)" in text
    assert "330 tokens (partial)" in text
    assert "R1 · 1.25 AIC" in text
    assert "R2 · 1.25 AIC" in text
    assert "shared · 1.25 AIC" in text
    assert "B · 3.75 AIC · 330 tokens · 80.0% cached input" in text
    assert "V1 · AIC unavailable" in text
    assert "R2 budget · 1/5 steps" in text


def test_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bwrap = shutil.which("bwrap")
    repo = install(tmp_path, monkeypatch)
    if bwrap:
        (tmp_path / "bin" / "bwrap").symlink_to(bwrap)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            '    if said.startswith("fail: "):',
            """    if said.startswith(("hello", "check docs")):
        assert "A visit is one attempt" in said
        assert ("## Worker:" in said) == said.startswith("hello")
        assert ("## Verifier:" in said) == said.startswith("check docs")
        assert "sole internal device coordination" in said
        assert os.environ["OMP_NUM_THREADS"] == "1"
        assert os.environ["CUDA_VISIBLE_DEVICES"] == ""
    if said.startswith("bad report"):
        return 'Progress\\nHMZ_RESULT: {"metrics":{}, "metrics":{}}'
    if said.startswith("ask:precision"):
        return "HMZ_ASK: Which precision?\\nFor the baseline only."
    if said.startswith("ask:"):
        return "I need input.\\nHMZ_ASK: " + said.splitlines()[0][4:]
    if said.startswith("measure"):
        proposal = dict(target="fusion",hypothesis="less traffic",gain="1 ms",
                        falsification="no change",cost="one run")
        return "I measured the baseline.\\nHMZ_RESULT: " + json.dumps(dict(
            finding="memory bound",evidence="trace #7",metrics={"ms":12.5},
            proposals=[proposal,dict(proposal,target=" FUSION ")]))
    if said.startswith("Graph decision"):
        assert "A visit is one attempt" in said
        assert "Default to approval" in said and "traceable" in said
        assert "proof of non-interference" in said
        if "Which precision?\\nFor the baseline only." in said:
            return "Reviewed.\\nHMZ_ANSWER: FP32\\nOnly for the baseline."
        if ("Should I use A or B" in said and '"job": "J2"' in said
                and '"status": "rejected"' in said):
            return "HMZ_ANSWER: Choose B."
        if "defer please" in said:
            return "HMZ_ANSWER: Ask the human to decide."
        if "malformed" in said:
            return "HMZ_ANSWER: yes\\nHMZ_ANSWER: no"
        return "HMZ_ANSWER: ABSTAIN\\nI need approval."
    if said.startswith("Graph console A"):
        if said.endswith(("探索融合", "探索融合 3 步")):
            return json.dumps({"text":"建议先研究输入融合。","actions":[
                {"op":"explore","params":{"message":"比较两个实现","steps":3}}]})
        if said.endswith("show paths"):
            return json.dumps({"view":"/graph"})
        return json.dumps({"text":"confirm","actions":[{"op":"pause","params":{}}]})
    if said.startswith("Graph exploration"):
        assert "A visit is one attempt" in said
        assert "distinct, falsifiable hypotheses" in said.split("State:\\n")[0]
        assert "Prefer on-demand leases" in said
        assert "Use work for interim review" in said
        assert "Default to approval" in said and "device-locks" in said
        view = json.loads(said.split("State:\\n")[1])
        if not view["run"]["steps"]:
            assert "distinct, falsifiable hypotheses" in said.split("State:\\n")[0]
            assert "Prefer on-demand leases" in said
        if view["run"]["message"] == "choose path":
            pending = view["parallelism"]["selected_without_visit"]
            assert any(view["edges"][e]["target"] == "child" for e in pending) == (
                not view["undecided"])
            if not view["run"]["steps"]:
                return '{"op":"wait"}'
            if not view["run"]["last"].get("error"):
                return '{"op":"done"}'
            if "Use decide" not in said:
                return '{"op":"done"}'
            return json.dumps(dict(op="decide",params=dict(
                edge=view["undecided"][0],decision="selected",reason="measure traffic")))
        if view["run"]["message"] == "fan out":
            edges = view["edges"]
            path = next((k for k,e in edges.items() if e["target"]=="timing"), None)
            if not path:
                return json.dumps(dict(op="edge",params=dict(
                    source="V5",target="timing",decision="selected",reason="variance")))
            if edges[path]["decision"] != "selected":
                return json.dumps(dict(op="decide",params=dict(
                    edge=path,decision="selected",reason="collect trials")))
            if "timing" not in view["nodes"]:
                return json.dumps(dict(op="visit",params=dict(
                    via=path,node="timing",goal="measure")))
            return '{"op":"done"}'
        if view["run"]["message"] == "autonomous continuation":
            queue = list(view["queue"].values())
            if not queue:
                return '{"op":"work","params":{"visit":"V5","task":"ask:unknown"}}'
            if view["visits"]["V5"]["status"] == "waiting":
                return '{"op":"done","params":{"blocked":"pending decision"}}'
            if len(queue) == 1 and queue[0]["status"] == "ready":
                return '{"op":"work","params":{"visit":"V5","task":"continue"}}'
            if queue[-1]["status"] == "worked":
                return '{"op":"done"}'
            return '{"op":"wait"}'
        if view["run"]["message"] == "explicit blocker":
            return '{"op":"action","params":{"done":"Blocked: cannot continue"}}'
        if view["run"]["message"] == "drain on failure":
            if not view["queue"]:
                return '{"op":"work","params":{"visit":"V5","task":"hello"}}'
            return 'broken JSON'
        if view["run"]["message"] == "bad plans":
            if not view["run"]["steps"]:
                return '{"op":"action","params":{"work":"V5"}}'
            if view["run"]["steps"] == 1 and not view["run"]["guidance"]:
                last = view["run"]["last"]
                if "answer" in last or 'Set op to "work"' not in last["error"]:
                    return '{"op":"done"}'
                return '```json\\n{"op":"wait"}\\n```'
            if view["run"]["steps"] == 1:
                return 'broken JSON'
            if "consecutive invalid plans" not in said:
                return '{"op":"done"}'
            return '{"op":"wait","op":"done"}'
        if not view["run"]["guidance"]:
            return '{"op":"action","params":{"wait":""}}'
        if not view["queue"]:
            return '{"op":"work","params":{"visit":"V5","task":"hello"}}'
        return '{"op":"action","params":{"done":""}}'
    if said.startswith("Graph conductor") and "Choose one action" in said:
        assert "Default to approval" in said
        if "extra" in said:
            return '{"op":"done"}'
        return '{"op":"visit","params":{"node":"other","goal":"extra","via":"E2"}}'
    if said.startswith("Graph conductor"):
        agent = said.split("Default agent: ")[-1].rstrip(".")
        params = {"visit":"V1", "task":"check docs", "agent":agent}
        return json.dumps({"op":"verify", "params":params})
    if said.startswith(("bench 11", "bench 10")):
        assert '"from_job":' in said
        assert "trace #7" in said and "trace#8" in said
    if said.startswith("bench "):
        commit = re.search(r"verify commit ([a-f0-9]+)", said).group(1)
        data = dict(protocol="median-v1",evidence="trace#8",metrics={"ms":int(said.split()[1])})
        if said.startswith("bench 8 mean"):
            data["protocol"] = "mean-v1"
        return "Checked.\\nPASS " + commit + "\\nHMZ_MEASURE: " + json.dumps(data) + "\\nNotes"
    if said.startswith("check docs"):
        if pathlib.Path("docs/result.md").read_text() == "working":
            return "PASS " + re.search(r"verify commit ([a-f0-9]+)", said).group(1)
        return "FAIL"
    if said.startswith("fail: "):""",
        )
    )

    def run(op: str, *args: str, refused: bool = False) -> Any:
        code = cli.main(["graph", op, "demo", *args, "--json"])
        output = capsys.readouterr()
        assert (code != 0) == refused, output
        return None if refused else json.loads(output.out)

    init = run("init", str(repo))
    spec = run("configure", "--cpu", "1", "--ram", "64")["profile"]
    work = Path(run("visit", "base", "baseline")["path"])
    run("visit", "next", "not ready", "--after", "V1", refused=True)
    run("edge", "V1", "other", "expensive", "deferred")
    run("visit", "other", "experiment", "--via", "E1", refused=True)
    run("edge", "E1", "other", "worth a try", "selected")
    stale = Path(run("visit", "other", "experiment", "--via", "E2")["path"])
    run("pause")
    run("work", "V1", AGENT, "hello", refused=True)
    run("resume")
    worker = run("work", "V1", AGENT, "hello")
    run("configure", "--cpu", "2", refused=True)
    assert run("show")["jobs"]["J1"]["fingerprint"] == spec["fingerprint"]
    assert (work / "landed.txt").read_text().startswith("hello\n")
    (work / "docs").mkdir()
    (work / "docs/result.md").write_text("bad")
    assert run("verify", "V1", AGENT, "check docs")["status"] == "rejected"
    run("publish", "V1", refused=True)
    (work / "docs/result.md").write_text("working")
    (work / "tools").mkdir()
    (work / "tools/test.py").write_text("print(42)")
    (work / "prompts").mkdir()
    (work / "prompts/work.md").write_text("worker template")
    (work / "docs/memory.md").write_text("approved knowledge")
    observer = run("observe", AGENT, "status")
    assert "rejected" in observer["answer"]
    run("direct", AGENT, "verify", "--allow", "pause", refused=True)
    conductor = run("direct", AGENT, "verify", "--allow", "verify")
    review = conductor["result"]
    assert (
        len({observer["chat"], conductor["chat"], review["chat"], worker["chat"]}) == 4
    )
    assert review["chat"] != worker["chat"]
    assert review["status"] == "verified"
    (work / "docs/result.md").write_text("changed afterwards")
    assert run("publish", "V1")["commit"] == review["candidate"]
    (stale / "docs").mkdir()
    (stale / "docs/result.md").write_text("working")
    assert run("verify", "V2", AGENT, "check docs")["status"] == "verified"
    run("publish", "V2", refused=True)
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        == init["base"]
    )
    next_visit = Path(run("visit", "base", "measure again", "--after", "V1")["path"])
    assert (next_visit / "docs/result.md").read_text() == "working"
    assert (next_visit / "tools/test.py").read_text() == "print(42)"
    (next_visit / "docs/memory.md").write_text("unpublished")
    shared = run("work", "V3", AGENT, "hello")["answer"]
    assert '"visit": "V3", "node": "base", "goal": "measure again"' in shared
    assert "Only propose distinct alternatives" in shared
    assert "worker template" in shared
    assert "approved knowledge" in shared
    assert "tools/test.py" in shared
    assert "unpublished" not in shared
    overview = run("show")
    assert overview["visits"]["V1"]["status"] == "published"
    assert "check docs" not in json.dumps(overview)
    assert overview["edges"]["E2"]["source"] == "E1"
    events = run("history")["events"]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert run("run", AGENT, "plan", "--steps", "3")["steps"] == 2
    solved = run("work", "V3", AGENT, "ask:precision")
    assert solved["reply"] == "FP32\nOnly for the baseline."
    continuation = run("work", "V3", AGENT, "continue")["answer"]
    assert json.dumps(solved["reply"]) in continuation
    granted = run("work", "V4", AGENT, "ask:May I proceed?")
    assert granted["route"] == "closed"
    assert granted["by"] == "policy"
    assert "Default to approval" in granted["reply"]
    assert "decision_chat" not in run("history")["events"][-1]["data"]
    choice = run("work", "V4", AGENT, "ask:Should I use A or B given J2?")
    assert choice["reply"] == "Choose B."
    for question in ("defer please", "unknown"):
        resolved = run("work", "V4", AGENT, f"ask:{question}")
        assert resolved["route"] == "closed"
        assert resolved["by"] == "policy"
        assert "Choose the best" in resolved["reply"]
    fallback = run("work", "V4", AGENT, "ask:malformed")
    assert fallback["route"] == "closed"
    assert "traceable" in fallback["reply"]
    failure = run("history")["events"][-1]["data"]
    assert failure["answer"] == "HMZ_ANSWER: yes\nHMZ_ANSWER: no"
    assert "Expected one" in failure["error"]
    assert fallback["question"] not in run("questions")["questions"]
    run("answer", fallback["question"], "override", refused=True)
    run("resolve", fallback["question"], refused=True)
    assert "Choose the best" in run("work", "V4", AGENT, "continue")["answer"]
    run("feedback", "b-first")
    q = run("work", "V3", AGENT, "ask:unknown")
    assert q["route"] == "user"
    abstention = run("history")["events"][-1]["data"]
    assert abstention["answer"] == "HMZ_ANSWER: ABSTAIN\nI need approval."
    assert "abstained" in abstention["error"]
    run("answer", q["question"], "yes")
    run("answer", q["question"], "duplicate", refused=True)
    run("feedback", "user")
    human = run("work", "V3", AGENT, "ask:precision")
    assert human["route"] == "user"
    assert run("questions")["questions"][human["question"]]["route"] == "user"
    run("answer", human["question"], "FP32")
    pending = run("verify", "V3", AGENT, "ask:accept baseline?")
    run("answer", pending["question"], "Check docs")
    run("work", "V3", AGENT, "edit", refused=True)
    (next_visit / "docs/result.md").write_text("changed while waiting")
    resumed = run("verify", "V3", AGENT, "check docs")
    assert resumed["candidate"] == pending["candidate"]
    assert resumed["status"] == "verified"
    edge = run("edge", "V3", "next", "candidate", "deferred")["edge"]
    run("decide", edge, "selected", "measure")
    run("visit", "next", "new path", "--via", edge)
    run("pause", "--visit", "V3")
    assert run("status")["visits"]["V5"]["held"] == "V3"
    run("work", "V5", AGENT, "hello", refused=True)
    run("resume", "--visit", "V3")
    run("pause")
    run("explore", AGENT, "await guidance", "--steps", "5")
    paused = run("status")
    assert paused["paused"]
    assert paused["run"]["steps"] == 0
    run("resume")

    def until(field: str, value: object) -> Any:
        deadline = time.monotonic() + 25
        while True:
            state = run("status")
            row = state["run"].get("last", {}) if field == "op" else state["run"]
            if row.get(field) == value:
                return state
            assert time.monotonic() < deadline, state["run"]
            time.sleep(0.1)

    idle = until("op", "wait")["run"]
    assert idle["steps"] == 0
    waiting = idle["last"]
    assert waiting["op"] == "wait"
    assert json.loads(waiting["answer"]) == {"op": "action", "params": {"wait": ""}}
    run("explore", AGENT, "duplicate", "--steps", "1", refused=True)
    run("steer", "continue V5")
    final = until("status", "done")
    assert final["nodes"]["next"] == ["V5"]
    assert [t["status"] for t in final["queue"].values()] == ["worked"]
    assert final["visits"]["V4"]["status"] == "worked"
    run("explore", AGENT, "explicit blocker", "--steps", "100")
    stopped = until("status", "failed")["run"]
    assert stopped["steps"] == 1
    assert stopped["error"] == "Blocked: cannot continue"
    run("explore", AGENT, "bad plans", "--steps", "100")
    assert until("op", "wait")["run"]["steps"] == 1
    run("steer", "retry")
    failed = until("status", "failed")
    assert failed["run"]["steps"] == 6
    assert "5 consecutive invalid plans" in failed["run"]["error"]
    assert failed["queue"] == {}
    assert failed["jobs"] == final["jobs"]

    run("feedback", "b-only")
    run("explore", AGENT, "autonomous continuation", "--steps", "20")
    continued = until("status", "done")
    first, second = continued["queue"].values()
    assert first["status"] == "ready"
    assert second["status"] == "worked"
    assert "Choose the best" in second["summary"]
    run("feedback", "user")

    run("pause", "--visit", "V5")
    run("explore", AGENT, "drain on failure", "--steps", "100")
    draining = until("status", "draining")
    assert draining["run"]["target"] == "failed"
    assert "5 consecutive invalid plans" in draining["run"]["reason"]
    assert [t["status"] for t in draining["queue"].values()] == ["queued"]
    event = run("history")["events"][-1]
    assert event["kind"] == "draining"
    schema = (
        Path(__file__).resolve().parents[3]
        / "prot/daemon/schemas/graph-event.schema.json"
    )
    validator: Any = Draft202012Validator(json.loads(schema.read_text("utf-8")))
    validator.validate(event)
    del event["data"]["reason"]
    assert not validator.is_valid(event)
    run("steer", "too late", refused=True)
    run("explore", AGENT, "duplicate", "--steps", "1", refused=True)
    run("resume", "--visit", "V5")
    drained = until("status", "failed")
    assert [t["status"] for t in drained["queue"].values()] == ["worked"]
    assert "target" not in drained["run"]

    def console(lines: str) -> str:
        monkeypatch.setattr("sys.stdin", io.StringIO(lines))
        assert cli.main(["graph", "console", "demo", "--agent", AGENT]) == 0
        return capsys.readouterr().out

    views = console("/help\n/graph\n/pending\n/compare V1 V3\n/compare V1 V1\n/quit\n")
    assert "/compare V1 V2" in views
    assert "5 consecutive invalid plans" in views
    assert "E1 -> other [deferred]" in views
    assert "E2 -> other [selected]" in views
    assert f"B | {fallback['question']} V4" not in views
    assert "J2 verify [rejected]" in views
    assert resumed["candidate"] in views
    assert "Error: Expected /graph" in views
    assert "Confirm:" not in views
    assert "E2 -> other [selected]" in console("show paths\n/quit\n")
    run("work", "V5", AGENT, "ask:", refused=True)
    failure = run("history")["events"][-1]["data"]
    assert failure["answer"].rstrip() == "I need input.\nHMZ_ASK:"
    assert "nonempty decision" in failure["error"]
    run("work", "V5", AGENT, "bad report", refused=True)
    failure = run("history")["events"][-1]["data"]
    assert failure["answer"] == 'Progress\nHMZ_RESULT: {"metrics":{}, "metrics":{}}'
    assert "Duplicate JSON fields" in failure["error"]
    assert any(
        j["status"] == "failed" and j["visit"] == "V5"
        for j in run("status")["jobs"].values()
    )
    run("work", "V5", AGENT, "measure")
    proposals = [e for e in run("status")["edges"].values() if e.get("proposal")]
    assert len(proposals) == 1
    proposal = proposals[0]["edge"]
    run("visit", "fusion", "trial", "--via", proposal, refused=True)
    branch = run("edge", proposal, "child", "extend", "selected")["edge"]
    run("visit", "child", "trial", "--via", branch, refused=True)
    assert proposal in console("/pending\n/quit\n")
    run("feedback", "b-only")
    assert proposal not in console("/pending\n/quit\n")
    run("explore", AGENT, "choose path", "--steps", "6")
    chosen = until("status", "done")["edges"][proposal]
    assert chosen["by"] == "B"
    assert chosen["decision"] == "selected"
    assert chosen["reason"] == "measure traffic"
    run("visit", "child", "trial", "--via", branch)
    run("feedback", "b-first")
    run("visit", "child", "trial", "--via", branch, refused=True)
    run("explore", AGENT, "fan out", "--steps", "8")
    denied = until("status", "failed")
    assert "human selection" in denied["run"]["error"]
    timing = next(k for k, e in denied["edges"].items() if e["target"] == "timing")
    assert denied["edges"][timing]["decision"] == "deferred"
    run("feedback", "b-only")
    run("explore", AGENT, "fan out", "--steps", "6")
    advanced = until("status", "done")
    assert advanced["nodes"]["timing"]
    assert advanced["edges"][timing]["by"] == "B"
    run("decide", timing, "rejected", "too costly")
    run("explore", AGENT, "fan out", "--steps", "6")
    overridden = until("status", "failed")
    assert "Human decision takes precedence" in overridden["run"]["error"]
    assert overridden["edges"][timing]["decision"] == "rejected"
    run("feedback", "user")
    run("decide", proposal, "selected", "worth testing")
    run("visit", "fusion", "trial", "--via", proposal)
    folder = Path(final["visits"]["V5"]["path"])
    (folder / ".gitignore").write_text("scratch.bin\n")
    ignored = folder / "scratch.bin"
    ignored.write_bytes(b"keep")
    run("archive", "V5", refused=True)
    assert ignored.read_bytes() == b"keep"
    ignored.unlink()
    binary = folder / "data.bin"
    binary.write_bytes(bytes(range(256)))
    store = places.state() / "graphs/demo/patches"
    store.mkdir(exist_ok=True)
    filler = store / "quota.gz"
    with filler.open("wb") as stream:
        stream.truncate(64 * 1024 * 1024)
    run("archive", "V5", refused=True)
    assert binary.read_bytes() == bytes(range(256))
    filler.unlink()
    archived = run("archive", "V5")
    assert not folder.exists()
    run("work", "V5", AGENT, "hello", refused=True)
    research = console("/research\n/quit\n")
    assert "trace #7" in research
    assert "12.5" in research
    assert "archived" in research
    patch = store / f"{archived['digest']}.gz"
    original = patch.read_bytes()
    patch.write_bytes(b"damaged")
    run("restore", "V5", refused=True)
    assert not folder.exists()
    patch.write_bytes(original)
    run("restore", "V5")
    assert binary.read_bytes() == bytes(range(256))
    assert run("archive", "V5")["digest"] == archived["digest"]
    assert "1 patches" in console("/research\n/quit\n")
    run("restore", "V5")
    parent = run("verify", "V5", AGENT, "bench 12")
    binary.write_bytes(b"later change")
    run("visit", "fusion", "missing path", "--from-job", parent["job"], refused=True)
    args = ("visit", "fusion", "fork", "--via", proposal, "--from-job")
    run(*args, worker["job"], refused=True)
    first, second = [run(*args, parent["job"]) for _ in range(2)]
    for fork in (first, second):
        assert fork["base"] == parent["candidate"] != fork["shared"]
        assert (Path(fork["path"]) / "data.bin").read_bytes() == bytes(range(256))
        run("publish", fork["visit"], refused=True)
    left, right = first["visit"], second["visit"]
    run("verify", left, AGENT, "bench 11")
    run("verify", right, AGENT, "bench 10")
    comparison = console(f"/compare {left} {right}\n/research\n/quit\n")
    assert "ms: 11 -> 10" in comparison
    assert f"V5/{parent['job']} [verified]" in comparison
    assert "trace#8" in comparison
    run("publish", left)
    run("publish", right, refused=True)
    historical = run(*args, "J2")
    assert (Path(historical["path"]) / "docs/result.md").read_text() == "bad"
    run("verify", historical["visit"], AGENT, "bench 8 mean")
    mismatch = console(f"/compare {left} {historical['visit']}\n/quit\n")
    assert "Not comparable: protocol mismatch" in mismatch
    assert "ms: 11 -> 8" not in mismatch
    run("publish", historical["visit"], refused=True)
    assert "Cancelled" in console("pause now\n N \n/quit\n")
    preview = console("探索融合\nno\n/quit\n")
    assert "等待确认" in preview
    assert "研究目标: 比较两个实现" in preview
    assert "规划步数上限: 100" in preview
    assert "规划步数上限: 3" in console("探索融合 3 步\nno\n/quit\n")
    assert '"params"' not in preview
    assert "已取消" in preview
    assert not run("status")["paused"]
    accepted = console("pause now\n/graph\nyse\n\n Y \n/usage\n/quit\n")
    assert accepted.count("Still pending") == 2
    assert "foreground_input" in accepted
    assert "Scope: entire graph" in accepted
    assert "Done · Pause new work" in accepted
    assert '"paused"' not in accepted
    assert run("status")["paused"]
    assert "foreground_output" in console("/usage\n/quit\n")


def test_exploration_budgets_and_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    if said.startswith("Graph exploration"):
        view = json.loads(said.split("State:\\n")[1])
        if view["run"]["message"] == "meter" and view["run"]["guidance"]:
            return '{"op":"work","params":{"visit":"V1","task":"over budget"}}'
        if view["run"]["status"] == "finalizing":
            assert "Report conclusions by direction" in said
            if view["run"]["message"] == "stop finalization":
                import time
                time.sleep(1)
                return '{"op":"done","params":{"summary":"discard me"}}'
            if not view["queue"]:
                return '{"op":"done","params":{"summary":"no jobs"}}'
            item, = view["queue"].values()
            if not view["run"]["finalization_calls"]:
                return '{"op":"verify","params":{"visit":"V1","task":"not allowed"}}'
            last = view["run"]["last"]
            if "answer" in last or "budget is exhausted" not in last["error"]:
                return '{"op":"wait"}'
            return json.dumps(dict(op="done",params=dict(
                summary=item["status"],checkpoint=item["summary"])))
        if view["run"]["message"] == "queue" and not view["queue"]:
            return '{"op":"work","params":{"visit":"V1","task":"queued"}}'
        return '{"op":"wait"}'
    if said.startswith("queued"):
        return "result from queued work"
""",
        )
    )

    def run(op: str, *args: str, refused: bool = False) -> Any:
        code = cli.main(["graph", op, "budget", *args, "--json"])
        output = capsys.readouterr()
        assert (code != 0) == refused, output
        return None if refused else json.loads(output.out)

    def until(status: str) -> Any:
        deadline = time.monotonic() + 15
        while True:
            state = run("status")
            current = state["run"]
            if current["status"] == "failed" and status != "failed":
                pytest.fail(str(current))
            if (
                current["status"] == status
                or current.get("last", {}).get("op") == status
            ):
                return state
            assert time.monotonic() < deadline, current
            time.sleep(0.05)

    run("init", str(repo))
    run("visit", "sample", "test")
    run("stop", refused=True)
    run("explore", AGENT, "queue", "--steps", "2", "--continuous", refused=True)
    run("pause", "--visit", "V1")
    run("explore", AGENT, "queue", "--continuous")
    active = until("wait")
    assert active["run"]["limit"] == "continuous"
    assert active["run"]["steps"] == 1
    assert run("stop")["run"] == active["run"]["run"]
    stopped = until("stopped")
    assert not stopped["jobs"]
    assert [t["status"] for t in stopped["queue"].values()] == ["cancelled"]
    run("explore", AGENT, "queue", "--steps", "1")
    assert until("draining")["run"]["target"] == "limit"
    run("resume", "--visit", "V1")
    reviewed = until("limit")
    assert reviewed["run"]["steps"] == 1
    assert reviewed["run"]["finalization_calls"] == 2
    assert reviewed["run"]["summary"] == "worked"
    assert reviewed["run"]["checkpoint"] == "result from queued work"
    assert len(reviewed["queue"]) == len(reviewed["jobs"]) == 1
    run("pause", "--visit", "V1")
    run("explore", AGENT, "queue", "--continuous", "--max-seconds", "3")
    assert until("draining")["run"]["target"] == "limit"
    run("resume", "--visit", "V1")
    assert until("limit")["run"]["checkpoint"] == "result from queued work"
    run("pause")
    run("explore", AGENT, "wait", "--steps", "301", "--max-seconds", "1")
    timed = until("limit")["run"]
    assert timed["steps"] == 0
    assert timed["limit"] == "301"
    assert timed["elapsed_seconds"] >= 1
    assert "Time budget" in timed["reason"]
    assert timed["summary"] == "no jobs"
    run("explore", AGENT, "stop finalization", "--max-seconds", "1")
    until("finalizing")
    run("stop")
    interrupted = until("stopped")["run"]
    assert interrupted["finalization_calls"] == 1
    assert interrupted["last"]["op"] == "superseded"
    assert "summary" not in interrupted
    run("resume")
    run("explore", AGENT, "queue", "--max-tokens", "1000")
    unavailable = until("failed")
    assert not unavailable["queue"]
    assert "Token usage unavailable" in unavailable["run"]["error"]
    assert unavailable["run"]["limit"] == "100"

    class Meter(CopilotUsage):
        tokens = 10

        def read(self, ident: str) -> dict[str, Any]:
            return self.update({}, {"totalTokens": self.tokens})

    meter = Meter()
    monkeypatch.setitem(ADAPTERS, meter.name, meter)
    run("explore", AGENT, "meter", "--continuous", "--max-tokens", "20")
    assert until("wait")["run"]["tokens"] == 10
    meter.tokens = 20
    run("steer", "continue")
    metered = until("limit")
    usage = [
        int(e["data"]["tokens"])
        for e in run("history")["events"]
        if e["seq"] > unavailable["revision"] and e["kind"] == "usage"
    ]
    assert usage[:2] == [10, 20]
    # The two rejected attempts rotate B to a new metered session.
    assert metered["run"]["tokens"] == 40
    assert metered["run"]["steps"] == 0
    assert "Token budget" in metered["run"]["reason"]
    assert metered["run"]["finalization_calls"] == 3
    assert "budget is exhausted" in metered["run"]["finalization_error"]
    assert not metered["queue"]


def test_force_stop_and_graph_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\\n")[1])
        if state["run"]["status"] == "finalizing":
            return '{"op":"done","params":{"summary":"finished"}}'
        if not state["queue"]:
            return json.dumps(dict(op="work",params=dict(
                visit="V1",devices="on-demand",task=state["run"]["message"])))
        return '{"op":"wait"}'
    if said.startswith("block"):
        import time
        time.sleep(40)
        return "unexpected"
    if said.startswith("sample"):
        assert "0-32 numeric keys" in said
        return "HMZ_RESULT: "+json.dumps(dict(finding="fast",evidence="log",
            metrics={"ms":12},proposals=[],outcome="success"))
    if said.startswith("measure"):
        commit = re.search(r"verify commit ([a-f0-9]+)", said).group(1)
        return "PASS "+commit+"\\nHMZ_MEASURE: "+json.dumps(dict(
            protocol="median",evidence="replay",metrics={"ms":13}))
""",
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "force", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    def until(status: str) -> Any:
        deadline = time.monotonic() + 20
        while True:
            state = run("status")
            if state["run"]["status"] == status and (
                status != "draining" or state["jobs"].get("J1", {}).get("chat")
            ):
                return state
            assert time.monotonic() < deadline, state["run"]
            time.sleep(0.1)

    run("init", str(repo))
    assert run("summary")["latest"] == {}
    run("visit", "trial", "compare")
    run("explore", AGENT, "block", "--steps", "1")
    until("draining")
    run("stop")
    run("stop", "--force")
    stopped = until("stopped")
    assert stopped["jobs"]["J1"]["status"] == "cancelled"
    assert run("summary")["latest"]["assignments"] == {"cancelled": 1}
    run("explore", AGENT, "sample", "--steps", "1")
    until("limit")
    check = run("verify", "V1", AGENT, "measure")
    result = run("summary")
    assert result["jobs"] == {"cancelled": 1, "worked": 1, "verified": 1}
    assert result["latest"]["assignments"] == {"worked": 1}
    assert result["candidates"] == {"V1": check["candidate"]}
    metrics = run("metrics")
    assert metrics["revision"] == result["revision"]
    assert set(metrics["records"]) == {"J2", "J3"}
    assert metrics["records"]["J2"]["metrics"] == {"ms": 12}
    assert metrics["records"]["J3"]["source"] == "measurement"
    assert metrics["records"]["J3"]["metrics"] == {"ms": 13}


def test_gpu_planning_and_cancelled_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    smi = tmp_path / "bin" / "nvidia-smi"
    smi.write_text(
        "#!/bin/sh\necho '0, GPU-a, 2048, 535'\necho '1, GPU-b, 2048, 535'\n"
    )
    smi.chmod(0o755)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\\n")[1])
        if not state["run"]["steps"]:
            return '{"op":"work","params":{"visit":"V1","task":"missing devices"}}'
        if not state["queue"] and "Specify devices" in said:
            return json.dumps(dict(op="work", params=dict(
                visit="V1", task="cancel", devices="exclusive:gpu:1")))
        if any(q["status"] == "cancelled" for q in state["queue"].values()):
            return '{"op":"done"}'
        return '{"op":"wait"}'
    if said.startswith(("cancel", "check snapshot")):
        from pathlib import Path
        root = Path.cwd().parent
        assert str(root) in said and (root / "V2" / "result").read_text() == "shared"
    if said.startswith("cancel"):
        assert os.environ["CUDA_VISIBLE_DEVICES"] == "GPU-b"
        return "HMZ_ASK: approve?\\nInfo: Operation cancelled by user"
    if said.startswith("check snapshot"):
        assert os.environ["CUDA_VISIBLE_DEVICES"] == "GPU-a,GPU-b"
        assert "Shared research graph gpu:" in said and "read-only" in said
        assert "Run checks in memory" in said and "daemon persists your reply" in said
        assert "Previous cancellation" in said and "HMZ_ASK: approve?" in said
        assert '"prior_task": "cancel"' in said
        commit = re.search(r"verify commit ([a-f0-9]+)", said).group(1)
        return "PASS " + commit + "\\nOperation canceled by user."
    if said.startswith("reuse"):
        assert "Previous cancellation" in said and "partial_reply_tail" in said
        assert "HMZ_ASK: approve?" not in said and "Operation canceled by user." in said
        return os.environ["CUDA_VISIBLE_DEVICES"]
    if said.startswith("review records"):
        assert '"job": "J3"' in said and '"reply": "GPU-a,GPU-b"' in said
        assert '"partial_reply": "HMZ_ASK: approve?' in said
        assert '"truncated": false' in said
        return "checked"
    if said.startswith("experiment"):
        assert "Previous failure" not in said
        assert "Inside hmz device run read HMZ_DEVICE_CONTEXT directly" in said
        import subprocess
        cli = ["hmz", "device"]
        status = subprocess.run(cli + ["status"], capture_output=True, text=True)
        if status.returncode:
            return status.stderr
        context = json.loads(status.stdout)
        assert context == json.loads(os.environ["HMZ_DEVICE_CONTEXT"])
        assert context["devices"] == "on-demand" and not os.environ["CUDA_VISIBLE_DEVICES"]
        for mode,code in [("shared",7),("exclusive",0)]:
            script = ("import os,sys,json; assert 'HMZ_DEVICE_TOKEN' not in os.environ;"
                      "assert json.loads(os.environ['HMZ_DEVICE_CONTEXT'])['devices'] == "
                      +repr(mode+":gpu:GPU-a")+";"
                      "assert os.environ['CUDA_VISIBLE_DEVICES'] == 'GPU-a';"
                      "sys.exit("+str(code)+")")
            child = subprocess.run(cli + ["run","--devices",mode+":gpu:any","--",
                                    sys.executable,"-c",script], capture_output=True, text=True)
            if child.returncode != code:
                return "unexpected child exit: " + str(child.returncode) + child.stderr
        return "HMZ_RESULT: " + json.dumps(dict(finding="partial", evidence="logs",
            metrics={}, proposals=[], outcome="partial",
            reason="first failed", checkpoint="run2"))""",
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "gpu", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    run("init", str(repo))
    run("configure", "--gpu", "0,1", "--ram", "1")
    run("visit", "base", "measure")
    other = Path(run("visit", "evidence", "share")["path"])
    (other / "result").write_text("shared")
    run("explore", AGENT, "check admission", "--steps", "10")
    deadline = time.monotonic() + 25
    while (state := run("status"))["run"]["status"] == "running":
        assert time.monotonic() < deadline, state["run"]
        time.sleep(0.1)
    assert state["run"]["status"] == "done"
    [ticket] = state["queue"].values()
    assert ticket["status"] == "cancelled"
    assert ticket["devices"] == "exclusive:gpu:GPU-b"
    assert "cancelled" in ticket["summary"]
    assert state["questions"] == {}
    assert cli.main(["graph", "verify", "gpu", "V1", AGENT, "check snapshot"]) == 1
    assert "cancelled" in capsys.readouterr().err
    events = run("history")["events"]
    assert any(e["kind"] == "plan" and e["data"]["op"] == "invalid" for e in events)
    assert events[-1]["kind"] == "failed"
    assert events[-1]["data"]["answer"].startswith("PASS ")
    assert run("status")["visits"]["V1"]["status"] == "cancelled"
    assert run("work", "V1", AGENT, "reuse")["answer"] == "GPU-a,GPU-b"
    assert run("verify", "V2", AGENT, "review records J1/J3")["answer"] == "checked"
    result = run("work", "V1", AGENT, "experiment", "--devices", "on-demand")
    assert result.get("outcome") == "partial", result["answer"]
    job = run("status")["jobs"][result["job"]]
    assert job["status"] == "worked"
    assert job["checkpoint"] == "run2"
    commands = json.loads(job["commands"])
    assert [(c["devices"], c["exit_code"]) for c in commands] == [
        ("shared:gpu:GPU-a", 7),
        ("exclusive:gpu:GPU-a", 0),
    ]
    assert all(c["wait_ms"] >= 0 and c["held_ms"] >= 0 for c in commands)


def test_graph_evidence_snapshot_and_mixed_reply_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    from pathlib import Path
    if said.startswith("original"):
        return "first" * 2000 + "scope at the end"
    if said.startswith("mixed"):
        return 'HMZ_RESULT: {}\\nHMZ_ASK: Supply J1?'
    if said.startswith("inspect"):
        folder = Path(said.split("Current graph evidence directory: ")[1].splitlines()[0])
        assert not folder.is_relative_to(Path.cwd())
        assert "scope at the end" not in said
        assert (folder/"J1.txt").read_text().endswith("scope at the end")
        failure = (folder/"J2.txt").read_text()
        assert "Partial reply (inspection only)" in failure
        assert "Conflicting HMZ_RESULT and HMZ_ASK" in failure
        assert "Choose exactly one response mode" in said
        return str(folder)""",
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "records", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    run("init", str(repo))
    run("visit", "first", "collect")
    run("visit", "second", "inspect")
    run("work", "V1", AGENT, "original")
    assert cli.main(["graph", "work", "records", "V2", AGENT, "mixed"]) == 1
    assert "Conflicting HMZ_RESULT" in capsys.readouterr().err
    assert not run("status")["questions"]
    folder = Path(run("verify", "V2", AGENT, "inspect J1 and J2")["answer"])
    assert folder.is_absolute()
    assert not folder.exists()


def test_result_arriving_during_done_gets_a_fresh_closeout_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            '''def answer(said):
    import time
    def wait_for(path):
        for _ in range(300):
            if path.exists():
                return
            time.sleep(0.05)
        raise TimeoutError(str(path))
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\\n")[1])
        if not state["queue"]:
            return '{"op":"work","params":{"visit":"V1","task":"late result"}}'
        if not state.get("closeout_review"):
            (own / "planning").touch()
            wait_for(own / "release-plan")
        else:
            item, = state["queue"].values()
            assert item["summary"] == "late evidence"
            assert state["closeout_review"]["work_by_visit"]["V1"] == {item["job"]:"unknown"}
        return '{"op":"done"}'
    if said.startswith("late result"):
        wait_for(own / "planning")
        return "late evidence"''',
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "race", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    run("init", str(repo))
    run("visit", "sample", "test")
    run("explore", AGENT, "review", "--steps", "4")
    deadline = time.monotonic() + 20
    while (state := run("status"))["run"]["status"] == "running":
        if any(t["status"] == "worked" for t in state["queue"].values()):
            (tmp_path / "claude" / "release-plan").touch()
        assert time.monotonic() < deadline, state["run"]
        time.sleep(0.05)
    assert state["run"]["status"] == "done"
    assert state["run"]["steps"] == 2
    assert [
        e["data"]["op"] for e in run("history")["events"] if e["kind"] == "plan"
    ] == ["work", "superseded", "done"]


def test_blocked_experiment_requires_changed_plan_and_reuses_job_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            '''def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\\n")[1])
        queue = list(state["queue"].values())
        if any(q["status"] in ("queued","running") for q in queue):
            return '{"op":"wait"}'
        if len(queue) >= 2:
            review = state["closeout_review"]
            assert review["work_by_visit"]["V1"] == {
                queue[0]["job"]:"blocked", queue[1]["job"]:"unknown"}
            assert not review["verification_by_visit"]
            return '{"op":"done"}'
        if queue:
            assert state["blocker_review"][0]["job"] == queue[0]["job"]
            assert "invented gate" in state["blocker_review"][0]["reply"]
        task,devices = "smoke","shared:remote:lab"
        if queue and "Unchanged experiment" in state["run"]["last"].get("error",""):
            task,devices = "repair "+queue[0]["checkpoint"],"none"
        return json.dumps(dict(op="work",params=dict(visit="V1",task=task,devices=devices)))
    if said.startswith("smoke"):
        import subprocess
        for mode in ("shared","exclusive"):
            child = subprocess.run(["hmz","device","run","--devices",mode+":remote:lab",
                                    "--","true"],capture_output=True,text=True)
            if mode == "shared":
                assert child.returncode == 0,child.stderr
            else:
                assert child.returncode != 0 and "outside job lease" in child.stderr
        return "HMZ_RESULT: "+json.dumps(dict(finding="blocked",evidence="log",
            outcome="blocked",reason="invented gate",checkpoint="collector",
            metrics={},proposals=[]))
    if said.startswith("repair collector"):
        assert "No device commands can acquire a lease" in said
        return "repaired"''',
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "blocked", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    run("init", str(repo))
    run("visit", "smoke", "check")
    run("explore", AGENT, "recover", "--steps", "12")
    deadline = time.monotonic() + 25
    while (state := run("status"))["run"]["status"] == "running":
        assert time.monotonic() < deadline, state["run"]
        time.sleep(0.1)
    assert state["run"]["status"] == "done", state["queue"]
    blocked, repair = state["queue"].values()
    assert blocked["outcome"] == "blocked"
    assert repair["summary"] == "repaired"
    (command,) = json.loads(state["jobs"][blocked["job"]]["commands"])
    assert command["devices"] == "shared:remote:lab"
    assert command["exit_code"] == 0
    assert command["command"] == "C1"


def test_device_leases_schedule_parallel_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\\n")[1])
        queue = list(state["queue"].values())
        parallel = state["parallelism"]
        assert parallel["selected_without_visit"] == ["E2"]
        assert set(parallel["idle_candidates"]) == {
            f"V{i+1}" for i in range(len(queue), 5)}
        assert set(parallel["queued"]) == {q["id"] for q in queue if q["status"] == "queued"}
        assert set(parallel["running"]) == {
            j for j,v in state["jobs"].items() if v["status"] == "running"}
        assert parallel["waiting_for"] == {
            q["id"]:q["waiting_for"] for q in queue if q.get("waiting_for")}
        leases = ["shared:remote:lab", "shared:remote:lab", "exclusive:remote:lab",
                  "none", "shared:remote:lab"]
        if len(queue) < len(leases):
            i = len(queue)
            return json.dumps(dict(op="work",params=dict(
                visit=f"V{i+1}",task=f"stage{i}",devices=leases[i])))
        if all(t["status"] == "worked" for t in queue):
            return '{"op":"done"}'
        return '{"op":"wait","params":{"reason":"waiting for independent work and leases"}}'
    if said.startswith("stage"):
        import time
        assert os.environ["CUDA_VISIBLE_DEVICES"] == ""
        if said.startswith(("stage0", "stage1")):
            assert "Device lease for this job: shared:remote:lab" in said
            for _ in range(600):
                if pathlib.Path("release").exists():
                    break
                time.sleep(0.05)
        return "completed " + said.splitlines()[0]
    if said.startswith("verify lease"):
        assert "Device lease for this job: exclusive:remote:lab" in said
        from concurrent.futures import ThreadPoolExecutor, wait
        from hmz.reach import Route, dial
        from hmz.sdk.client import Client
        route = Route("unix", path=os.environ["HMZ_DEVICE_SOCKET"])
        token = os.environ["HMZ_DEVICE_TOKEN"]
        device = "exclusive:remote:lab"
        with (Client.over(dial(route), kind="cli") as first,
              Client.over(dial(route), kind="cli") as second):
            with Client.over(dial(route), kind="cli") as interrupted:
                interrupted.graphs.device(token, "acquire", devices=device)
            # Disconnecting without release must not strand the next command.
            first.graphs.device(token, "acquire", devices=device)
            with ThreadPoolExecutor(1) as executor:
                other = executor.submit(second.graphs.device, token, "acquire", devices=device)
                try:
                    assert not wait([other], timeout=0.3).done
                finally:
                    first.graphs.device(token, "release", exit_code=0)
                assert other.result(timeout=5)["devices"] == device
                second.graphs.device(token, "release", exit_code=0)
        return "PASS " + re.search(r"verify commit ([a-f0-9]+)", said).group(1)""",
        )
    )

    def run(op: str, *args: str) -> Any:
        assert cli.main(["graph", op, "devices", *args, "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    run("init", str(repo))
    visits = [Path(run("visit", f"node{i}", "parallel")["path"]) for i in range(5)]
    run("edge", "V1", "original", "defer original path", "deferred")
    run("edge", "E1", "alternative", "independent follow-up", "selected")
    run("explore", AGENT, "parallel", "--steps", "30")
    deadline = time.monotonic() + 25
    try:
        while True:
            state = run("status")
            queue = list(state["queue"].values())
            if (
                len(queue) == 5
                and queue[3]["status"] == "worked"
                and queue[4].get("waiting_for")
            ):
                break
            assert time.monotonic() < deadline, state["run"]
            time.sleep(0.1)
        assert [q["status"] for q in queue] == [
            "running",
            "running",
            "queued",
            "worked",
            "queued",
        ]
        assert "held by devices/" in queue[2]["waiting_for"]
        assert queue[2]["id"] in queue[4]["waiting_for"]
        assert (
            cli.main(
                [
                    "graph",
                    "work",
                    "devices",
                    "V3",
                    AGENT,
                    "busy",
                    "--devices",
                    "exclusive:remote:lab",
                ]
            )
            == 1
        )
        assert "held by devices/" in capsys.readouterr().err
    finally:
        for folder in visits[:2]:
            (folder / "release").touch()
    while (state := run("status"))["run"]["status"] == "running":
        assert time.monotonic() < deadline, state["run"]
        time.sleep(0.1)
    assert state["run"]["status"] == "done"
    assert state["run"]["steps"] == 6
    assert [j["visit"] for j in state["jobs"].values()][-2:] == ["V3", "V5"]
    verified = run(
        "verify", "V3", AGENT, "verify lease", "--devices", "exclusive:remote:lab"
    )
    assert verified["status"] == "verified"
    commands = json.loads(verified["commands"])
    assert commands[0]["exit_code"] == "interrupted"
    assert commands[1]["held_ms"] >= 250
    assert commands[2]["wait_ms"] >= 250
    summary = run("metrics")["commands"]["exclusive:remote:lab"]
    assert summary["count"] == len(commands)
    for key in ("wait_ms", "held_ms"):
        assert summary[key]["max"] == max(c[key] for c in commands)
        assert summary[key]["median"] <= summary[key]["p95"] <= summary[key]["max"]


def test_phone_lease_hands_off_before_job_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            r'''def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\n")[1])
        if len(state["queue"]) < 2:
            return json.dumps(dict(op="work", params=dict(
                visit="V"+str(len(state["queue"])+1), devices="on-demand", task="phone")))
        if all(t["status"] == "worked" for t in state["queue"].values()):
            return '{"op":"done"}'
        return '{"op":"wait"}'
    if said.startswith("phone"):
        import subprocess, time
        script = """import pathlib,time
pathlib.Path("acquired").touch()
for _ in range(500):
    if pathlib.Path("release").exists(): break
    time.sleep(0.05)
"""
        subprocess.run(["hmz", "device", "run", "--devices", "exclusive:remote:phone-a",
                        "--", sys.executable, "-c", script], check=True)
        pathlib.Path("analyzing").touch()
        for _ in range(500):
            if pathlib.Path("finish").exists(): break
            time.sleep(0.05)
        return "done"
''',
        )
    )
    call = Call(("graph", "console"), argparse.Namespace(graph="phones", agent=AGENT))

    def rpc(op: str, **params: str) -> dict[str, Any]:
        return call.client.call("graph." + op, {"graph": "phones", **params})

    paths: dict[str, Path] = {}
    try:
        rpc("init", repo=str(repo))
        for name in ("baseline", "candidate"):
            visit = rpc("visit", node=name, goal="measurement")
            paths[visit["visit"]] = Path(visit["path"])
        rpc("explore", agent=AGENT, message="compare")
        deadline = time.monotonic() + 30
        while True:
            jobs = rpc("status")["jobs"]
            leases = {
                lease["state"]: jid
                for jid, job in jobs.items()
                for lease in job.get("device_leases", [])
            }
            if "waiting" in leases and "held" in leases:
                break
            assert time.monotonic() < deadline, jobs
            time.sleep(0.05)
        owner, waiter = leases["held"], leases["waiting"]
        first, second = (paths[jobs[jid]["visit"]] for jid in (owner, waiter))
        [pending] = jobs[waiter]["device_leases"]
        assert pending["devices"] == "exclusive:remote:phone-a"
        assert f"held by phones/{owner}/" in pending["waiting_for"]
        assert pending["elapsed_seconds"] >= 0
        assert not (second / "acquired").exists()
        (first / "release").touch()
        while not ((first / "analyzing").exists() and (second / "acquired").exists()):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        jobs = rpc("status")["jobs"]
        assert jobs[owner]["status"] == "running"
        assert jobs[owner]["device_leases"] == []
        assert jobs[waiter]["device_leases"][0]["state"] == "held"
        (second / "release").touch()
        for path in paths.values():
            (path / "finish").touch()
        while (state := rpc("status"))["run"]["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert state["run"]["status"] == "done"
        assert all("device_leases" not in job for job in state["jobs"].values())
    finally:
        for path in paths.values():
            (path / "release").touch()
            (path / "finish").touch()
        call.close()


def test_graph_browser_preserves_prompt_and_pending_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = install(tmp_path, monkeypatch)
    call = Call(("graph", "console"), argparse.Namespace(graph="demo", agent=AGENT))
    master, slave = os.openpty()
    try:
        tty.setraw(slave)
        call.client.call("graph.init", {"graph": "demo", "repo": str(repo)})
        console = Console(call)
        console.keyboard = Keyboard(console, slave)
        console.terminal = Terminal("demo")
        output = io.StringIO()
        console.terminal.console = RichConsole(
            file=output, force_terminal=True, width=80, height=18
        )
        console.input_line.insert("draft")
        console.actions = [{"op": "pause", "params": {}}]
        before = console.rpc("status")
        os.write(master, b"\x1b[200~q\ryes\r\x1b[201~\x1b[B\rrq")
        console.line("/graph")
        rendered = output.getvalue()
        assert "\x1b[?1049h" in rendered
        assert "No visits yet." in rendered
        assert "\x1b[?1049l" in rendered
        assert console.input_line.text == "draft"
        assert console.actions == [{"op": "pause", "params": {}}]
        assert console.rpc("status")["revision"] == before["revision"]
        assert not call.client.chats.list(workspace=str(repo)).chats
    finally:
        os.close(master)
        os.close(slave)
        call.close()


def test_multiline_terminal_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = install(tmp_path, monkeypatch)
    call = Call(("graph", "console"), argparse.Namespace(graph="demo", agent=AGENT))
    master, slave = os.openpty()
    try:
        call.client.call("graph.init", {"graph": "demo", "repo": str(repo)})
        console = Console(call)
        sent: list[str] = []

        def receive(text: str) -> None:
            if text == "start":
                os.write(
                    master,
                    (
                        "前缀删尾\x1b[D\x1b[D\x1b[3~\x1b[200~行1\r\n行2\ry\n/quit\n\x1b[201~"
                        "末\x1b[C\n下一行\x1b[13;2u结束\r/quit\r"
                    ).encode(),
                )
            else:
                sent.append(text)

        monkeypatch.setattr(console, "line", receive)
        saved = termios.tcgetattr(slave)
        with (
            os.fdopen(slave, "r", closefd=False) as stdin,
            os.fdopen(slave, "w", closefd=False) as stderr,
        ):
            monkeypatch.setattr("sys.stdin", stdin)
            monkeypatch.setattr("sys.stderr", stderr)
            interact(console, "start")
        assert termios.tcgetattr(slave) == saved
        assert sent == ["前缀行1\n行2\ny\n/quit\n末尾\n下一行\n结束"]
        # The PTY may deliver the final mode reset in a separate read.
        output = b""
        while b"\x1b[?2004l" not in output and select.select([master], [], [], 1)[0]:
            chunk = os.read(master, 4096)
            if not chunk:
                break
            output += chunk
        assert b"\x1b[?2004h" in output
        assert b"\x1b[?2004l" in output
    finally:
        os.close(master)
        os.close(slave)
        call.close()


@pytest.mark.parametrize(
    ("keys", "rich"),
    [
        ("新令\x1b[D指\r", False),
        ("\x1b[200~改为\r\n新令\x1b[201~\x1b[D\x1b[A\x1b[B指\x1b\r", True),
    ],
)
def test_interrupt_foreground_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keys: str, rich: bool
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            """def answer(said):
    if said.endswith("slow"):
        import time
        time.sleep(20)
        return '{"text":"late","actions":[{"op":"pause","params":{}}]}'
    if said.endswith("新指令"):
        return '{"text":"replacement"}'""",
        )
    )
    call = Call(("graph", "console"), argparse.Namespace(graph="demo", agent=AGENT))
    master, slave = os.openpty()
    try:
        tty.setraw(slave)
        call.client.call("graph.init", {"graph": "demo", "repo": str(repo)})
        console = Console(call)
        console.keyboard = Keyboard(console, slave)
        replies: list[str] = []

        def emit(text: str) -> None:
            replies.append(text)
            if "中断" not in text:
                os.write(master, b"/quit\r")

        monkeypatch.setattr(console, "emit", emit)
        if rich:
            console.terminal = Terminal("demo")
            monkeypatch.setattr(console.terminal, "reply", emit)
        os.write(master, b"slow\r" + keys.encode())
        before = time.monotonic()
        console.keyboard.run(None)
        assert time.monotonic() - before < 15
        assert replies == ["A 已中断。", "replacement" if rich else "\nA  replacement"]
        assert not console.actions
        assert not console.rpc("status")["paused"]
        assert len(call.client.chats.list(workspace=str(repo)).chats) == 1
    finally:
        os.close(master)
        os.close(slave)
        call.close()


def test_reconcile_legacy_replies_on_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk import Refused
    from hmz.sdk.client import Client

    def resume(lines: str) -> str:
        monkeypatch.setattr("sys.stdin", io.StringIO(lines + "/quit\n"))
        assert beyond.main(["--resume", "legacy"]) == 0
        return capsys.readouterr().out

    with Client.local() as client:

        def rpc(op: str, **params: Any) -> Any:
            return client.call("graph." + op, {"graph": "legacy", **params})

        repo = tmp_path / "legacy"
        commit = rpc("init", repo=str(repo))["base"]
        rpc("visit", node="baseline", goal="measure")
        events = places.state() / "graphs/legacy/events"
        proposal = {
            "target": "fusion",
            "hypothesis": "traffic",
            "gain": "1ms",
            "cost": "low",
            "falsification": "slower",
        }
        report = json.dumps(
            {
                "finding": "slow",
                "evidence": "trace",
                "metrics": {},
                "proposals": [proposal],
            }
        )
        for job, role, candidate, status, answer in [
            ("J1", "work", "", "worked", "Progress\nHMZ_RESULT: " + report),
            ("J2", "verify", commit, "rejected", "Checked\nPASS " + commit),
        ]:
            base = {"visit": "V1", "job": job, "candidate": candidate}
            for kind, data in [
                ("started", {**base, "role": role, "agent": AGENT}),
                ("finished", {**base, "status": status, "answer": answer}),
            ]:
                seq = len(list(events.glob("*.json"))) + 1
                event = {"seq": seq, "at": time.time(), "kind": kind, "data": data}
                (events / f"{seq:012}.json").write_text(json.dumps(event))

        original = rpc("history")["events"]
        notice = resume("")
        assert "J1" in notice
        assert "J2" in notice
        assert "Confirm:" not in notice
        assert "fusion" in resume("/reconcile J1\nn\n")
        assert rpc("history")["events"] == original
        selection = {"job": "J2", "source": "6", "revision": 6}
        with pytest.raises(Refused):
            rpc("reconcile", **{**selection, "source": "4"})
        assert "Recorded correction" in resume("/reconcile J1\nY\n")
        with pytest.raises(Refused):
            rpc("reconcile", **selection)
        state = rpc("status")
        assert state["visits"]["V1"]["status"] == "rejected"
        assert state["edges"]["E1"]["decision"] == "deferred"
        assert "Recorded correction" in resume("/reconcile J2\nyes\n")
        state = rpc("status")
        assert (
            state["visits"]["V1"]["status"]
            == state["jobs"]["J2"]["status"]
            == "verified"
        )
        assert state["visits"]["V1"]["candidate"] == commit
        assert rpc("reconciliation")["items"] == []
        with pytest.raises(Refused):
            rpc("reconcile", **{**selection, "revision": state["revision"]})
        history = rpc("history")["events"]
        assert history[:-2] == original
        schema = (
            Path(__file__).resolve().parents[3]
            / "prot/daemon/schemas/graph-event.schema.json"
        )
        validator: Any = Draft202012Validator(json.loads(schema.read_text("utf-8")))
        for event in history[-2:]:
            validator.validate(event)
        assert [(e["kind"], e["data"]["source"]) for e in history[-2:]] == [
            ("reconciled", "4"),
            ("reconciled", "6"),
        ]


def test_beyond_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    workspace = tmp_path / "experiment"
    monkeypatch.setattr("sys.stdin", io.StringIO("/quit\n"))
    assert (
        beyond.main(["--repo", str(repo), "--workspace", str(workspace), "/graph"]) == 0
    )
    binding = json.loads((workspace / ".beyond.json").read_bytes())
    name = binding["graph"]
    assert "Graph r1" in capsys.readouterr().out
    recent = places.state() / "beyond/last.json"
    before = recent.read_bytes()
    assert beyond.main(["doctor"]) == 0
    assert "Read-only sandbox: OK" in capsys.readouterr().out
    assert recent.read_bytes() == before
    assert cli.main(["graph", "pause", name]) == 0
    assert beyond.main(["--resume", "missing"]) == 1
    assert beyond.main(["--workspace", str(workspace), "--repo", str(tmp_path)]) == 1
    for args in (["--resume"], ["--resume", name], ["--workspace", str(workspace)]):
        assert beyond.main(args) == 0
        output = capsys.readouterr().out
        assert name in output
        assert "paused" in output
    monkeypatch.chdir(repo)
    assert beyond.main([]) == 0
    default = capsys.readouterr().out
    assert name not in default
    assert beyond.main([]) == 0
    assert capsys.readouterr().out == default


def test_beyond_codex_account_only_applies_to_new_codex_graphs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin/codex"
    fake.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "assert sys.argv[1:] == ['login', '--device-auth']\n"
    )
    fake.chmod(0o755)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    def run(*args: str, status: int = 0) -> str:
        assert beyond.main(list(args)) == status
        captured = capsys.readouterr()
        return (captured.out + captured.err).strip()

    account = "--codex-account"
    assert run(account) == "local"
    run("--login-codex", "local", status=1)
    run("--login-codex", "research")
    run("--login-codex", "other")
    assert run(account) == "local"
    assert run(account, "research") == "research"
    assert run(account) == "research"
    run(account, "missing", status=1)
    assert run(account) == "research"
    assert not (places.state() / "beyond/last.json").exists()
    model = "codex/gpt-6.2-sol"
    named = "codex@research/gpt-6.2-sol"
    assert named in run("--repo", str(repo), "--agent", model)
    assert run(account, "local") == "local"
    assert named in run("--resume")
    assert named in run("--repo", str(repo))
    run("--resume", "--agent", model, status=1)
    assert model in run("--workspace", str(tmp_path / "second"), "--agent", model)
    run(account, "research")
    assert model in run("--resume")
    assert "copilot-rsi/" in run("--workspace", str(tmp_path / "third"))
    explicit = "codex@other/gpt-6.2-sol"
    assert explicit in run("--workspace", str(tmp_path / "fourth"), "--agent", explicit)
    absent = tmp_path / "missing"
    run("--workspace", str(absent), "--agent", "codex@missing/test", status=1)
    assert not absent.exists()


def test_beyond_binds_each_graph_independently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk import Refused
    from hmz.sdk.client import Client

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    repo = tmp_path / "repo"
    workspace = tmp_path / "workspace"
    codex = "codex/gpt-5"
    other = "codex/another"
    args = ["--repo", str(repo), "--workspace", str(workspace)]
    assert beyond.main([*args, "--agent", codex]) == 0
    name = json.loads((workspace / ".beyond.json").read_bytes())["graph"]
    assert codex in capsys.readouterr().out
    assert beyond.main(["--resume"]) == 0
    assert codex in capsys.readouterr().out
    assert beyond.main(["--repo", str(repo)]) == 0
    assert "copilot-rsi/gpt-6.1-sol" in capsys.readouterr().out
    recent = places.state() / "beyond/last.json"
    before = recent.read_bytes()
    for path in (args, ["--resume", name], ["--workspace", str(workspace)]):
        assert beyond.main([*path, "--agent", other]) == 1
        assert codex in capsys.readouterr().err
        assert recent.read_bytes() == before
    assert beyond.main(["--resume", name]) == 0
    assert codex in capsys.readouterr().out
    with Client.local() as client:
        for op, params in (
            ("explore", {"agent": other, "message": "test"}),
            ("feedback", {"policy": "b-only", "conductor": other}),
            ("work", {"agent": other, "visit": "V1", "task": "edit"}),
            (
                "verify",
                {"agent": codex, "conductor": other, "visit": "V1", "task": "check"},
            ),
        ):
            with pytest.raises(Refused, match="bound to codex"):
                client.call("graph." + op, {"graph": name, **params})
        assert client.call("graph.show", {"graph": name})["revision"] == 1


def test_beyond_infers_legacy_agent_and_refuses_mixed_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk.client import Client

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    graph = {"graph": "old"}
    with Client.local() as client:
        client.call("graph.init", {**graph, "repo": str(tmp_path / "old")})
        client.call(
            "graph.feedback", {**graph, "policy": "b-only", "conductor": "codex/gpt-5"}
        )
        assert beyond.main(["--resume", "old"]) == 0
        assert "codex/gpt-5" in capsys.readouterr().out
        path = places.state() / "console/old.json"
        state = json.loads(path.read_bytes())
        state["sessions"] = {"A:copilot/test": "legacy-chat"}
        path.write_text(json.dumps(state))
        assert beyond.main(["--resume", "old"]) == 1
        assert "cannot use" in capsys.readouterr().err
        assert client.call("graph.show", graph)["revision"] == 2


def test_beyond_preserves_a_console_only_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk.client import Client

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with Client.local() as client:
        client.call("graph.init", {"graph": "legacy", "repo": str(tmp_path / "repo")})
        path = places.state() / "console/legacy.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "sessions": {"background:codex/test": "old"},
                    "cursor": 1,
                    "pending": [],
                    "usage": {},
                    "memory": [],
                    "compactions": 0,
                }
            )
        )
        assert beyond.main(["--resume", "legacy"]) == 0
        assert "codex/test" in capsys.readouterr().out
        path.unlink()
        assert beyond.main(["--resume", "--agent", "copilot/test"]) == 1
        assert "bound to codex/test" in capsys.readouterr().err
        assert beyond.main(["--resume"]) == 0
        assert "codex/test" in capsys.readouterr().out


def test_existing_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "existing"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    original = repo / "original"
    original.write_text("committed")
    subprocess.run(["git", "add", "original"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.org",
            "-c",
            "user.name=test",
            "commit",
            "-qm",
            "test: baseline",
        ],
        cwd=repo,
        check=True,
    )
    original.write_text("private changes")
    assert cli.main(["graph", "init", "existing", str(repo), "--json"]) == 0
    capsys.readouterr()
    assert cli.main(["graph", "visit", "existing", "N", "goal", "--json"]) == 0
    checkout = Path(json.loads(capsys.readouterr().out)["path"])
    assert (checkout / "original").read_text() == "committed"
    assert original.read_text() == "private changes"


def test_planner_uses_committed_project_guides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            r"""def answer(said):
    if said.startswith("Graph exploration"):
        assert '"recipient": "B"' in said
        assert "pinned-method" in said and "edited-method" not in said
        assert "missing or not a regular file" in said and "truncated at" in said
        assert "secret-body" not in said
        assert "shared:remote:ID" in said and "exclusive remote command per" not in said
        state = json.loads(said.split("State:\n")[1])
        if not state["queue"]:
            return json.dumps(dict(op="work", params=dict(
                visit="V1", devices="none", task="inspect-guides")))
        completed = state["jobs"] and state["jobs"]["J1"]["status"] == "worked"
        return '{"op":"done"}' if completed else '{"op":"wait"}'
    if said.startswith("inspect-guides"):
        assert '"recipient": "work"' in said and '"tree_changed": false' in said
        assert "pinned-method" in said and "edited-method" not in said
        return "inspected"
""",
        )
    )

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
            cwd=repo,
            check=True,
        )

    git("init", "-q")
    folder = repo / "agents"
    folder.mkdir()
    (repo / "AGENTS.md").write_text(
        "[method](agents/SKILL.md) [gap](agents/missing.md) [too long](agents/large.md) "
        "[link](agents/link.md) [escape](agents/../secret.md) [file](secret.md)"
    )
    (repo / "secret.md").write_text("secret-body")
    (folder / "link.md").symlink_to("../secret.md")
    (folder / "large.md").write_text("x" * 13000)
    (folder / "SKILL.md").write_text("pinned-method")
    git("add", ".")
    git("commit", "-qm", "declared guides")
    call = Call(("graph", "console"), argparse.Namespace(graph="guides", agent=AGENT))

    def rpc(op: str, **params: str) -> dict[str, Any]:
        return call.client.call("graph." + op, {"graph": "guides", **params})

    try:
        rpc("init", repo=str(repo))
        (folder / "SKILL.md").write_text("edited-method")
        git("commit", "-qam", "different version")
        rpc("visit", node="baseline", goal="inspect")
        rpc("explore", agent=AGENT, message="inspect")
        deadline = time.monotonic() + 25
        while (state := rpc("status"))["run"]["status"] == "running":
            assert time.monotonic() < deadline, state["run"]
            time.sleep(0.05)
        assert state["run"]["status"] == "done", state["run"]
        assert state["jobs"]["J1"]["status"] == "worked"
    finally:
        call.close()


def test_phone_shared_readers_and_timing_barrier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the real foreground CLI and one host file lock across private visit dirs."""
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            r'''def answer(said):
    if said.startswith("Graph exploration"):
        state = json.loads(said.split("State:\n")[1])
        n = len(state["queue"])
        if n < 2:
            return json.dumps(dict(op="work", params=dict(
                visit=f"V{n+1}", devices="on-demand", task=f"reader{n+1}")))
        if all(t["status"] == "worked" for t in state["queue"].values()):
            return '{"op":"done"}'
        return '{"op":"wait"}'
    if said.startswith("reader"):
        import subprocess, time
        assert "flock -s" in said and "flock -x" in said
        def run(name, mode, flag):
            script = """import pathlib,time,sys,os,json
p = pathlib.Path(sys.argv[1])
ctx = json.loads(os.environ["HMZ_DEVICE_CONTEXT"])
assert "guidance" not in ctx
assert ("guidance_revision" in ctx) == (p.name != "shared")
p.touch()
for _ in range(600):
    if p.with_suffix(".release").exists(): break
    time.sleep(0.05)
else: raise TimeoutError()
"""
            return subprocess.Popen(["hmz","device","run","--devices",mode+":remote:phone-a",
                "--","flock",flag,"../phone.lock",sys.executable,"-c",script,name])
        first = run("shared","shared","-s")
        for _ in range(600):
            if pathlib.Path("again").exists(): break
            time.sleep(0.05)
        if said.startswith("reader1"):
            second = run("timing","exclusive","-x")
        else:
            update = json.loads(subprocess.check_output(["hmz","device","status"]))
            assert update["guidance"] == "late validation uses shared"
            assert update["guidance_read"] == update["guidance_revision"]
            second = run("late","shared","-s")
        assert first.wait() == 0 and second.wait() == 0
        return "done"
''',
        )
    )
    call = Call(("graph", "console"), argparse.Namespace(graph="barrier", agent=AGENT))

    def rpc(op: str, **params: str) -> dict[str, Any]:
        return call.client.call("graph." + op, {"graph": "barrier", **params})

    def until(held: int, waiting: int, *files: Path) -> list[dict[str, Any]]:
        deadline = time.monotonic() + 20
        while True:
            state = rpc("status")
            leases = [
                entry
                for j in state["jobs"].values()
                for entry in j.get("device_leases", [])
            ]
            modes = [entry["state"] for entry in leases]
            if (
                modes.count("held") == held
                and modes.count("waiting") == waiting
                and all(f.exists() for f in files)
            ):
                return leases
            assert state["run"]["status"] == "running", state["run"]
            assert time.monotonic() < deadline, (state["run"], leases)
            time.sleep(0.05)

    paths: list[Path] = []
    try:
        rpc("init", repo=str(repo))
        paths.extend(
            Path(rpc("visit", node=name, goal="verify")["path"])
            for name in ("first", "second")
        )
        first, second = paths
        (first.parent / "phone.lock").touch()
        rpc("explore", agent=AGENT, message="check phone isolation")
        until(2, 0, first / "shared", second / "shared")
        rpc("steer", message="late validation uses shared")
        events = rpc("history")["events"]
        revision = str(next(e["seq"] for e in events if e["kind"] == "steer"))
        for j in rpc("status")["jobs"].values():
            assert j["guidance_revision"] == revision
            assert "guidance_read" not in j
        (first / "again").touch()
        until(2, 1)
        (second / "again").touch()
        until(2, 2)
        (second / "shared.release").touch()
        leases = until(1, 2)
        assert any("(same job)" in lease.get("waiting_for", "") for lease in leases)
        assert not (first / "timing").exists()
        assert not (second / "late").exists()
        (first / "shared.release").touch()
        until(1, 1, first / "timing")
        assert not (second / "late").exists()
        (first / "timing.release").touch()
        until(1, 0, second / "late")
        (second / "late.release").touch()
        deadline = time.monotonic() + 15
        while (state := rpc("status"))["run"]["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert state["run"]["status"] == "done"
        by_visit = {j["visit"]: j for j in state["jobs"].values()}
        assert "guidance_read" not in by_visit["V1"]
        assert by_visit["V2"]["guidance_read"] == revision
        assert all(j["guidance_revision"] == revision for j in by_visit.values())
        timing = json.loads(by_visit["V1"]["commands"])[1]
        assert timing["wait_ms"] > 0
        assert timing["held_ms"] > 0
        assert timing["devices"] == "exclusive:remote:phone-a"
    finally:
        for path in paths:
            for name in ("again", "shared.release", "timing.release", "late.release"):
                (path / name).touch()
        call.close()


def test_graph_reviewed_combination_and_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = install(tmp_path, monkeypatch)
    fake = tmp_path / "bin" / "claude"
    fake.write_text(
        fake.read_text().replace(
            "def answer(said):",
            r"""def answer(said):
    if said.startswith("register"):
        return "HMZ_RESULT: " + json.dumps(dict(
            finding="measured", evidence="trace", metrics={"ms":12}, proposals=[],
            skills={"measure":"alternate the baseline"},artifacts=["rules.md"]))
    if said.startswith("review"):
        commit = re.search(r"verify commit ([a-f0-9]+)", said).group(1)
        data = dict(protocol="paired",evidence="reviewed",metrics={"ms":10})
        if said.startswith("review combo"):
            assert pathlib.Path("A").read_text() == "first"
            assert pathlib.Path("B").read_text() == "adapted"
            assert not pathlib.Path("C").exists()
            base = re.search(r'"base": "([a-f0-9]+)"', said).group(1)
            data.update(contributions={"J3":"checked the adapted B"},
                build=dict(revision=commit,parent=base,device="one",input="ids",
                           binary="child",baseline_binary="parent"),
                samples=[dict(scope="graph",shape="T64",mask="full",mode="replay",
                    repeats=3,baseline_ms=12,candidate_ms=10)],
                assessment=dict(precision="pass",speed="gain",promotion="recommend"))
        return "PASS " + commit + "\nHMZ_MEASURE: " + json.dumps(data)
""",
        )
    )

    def run(op: str, *args: str, refused: bool = False) -> Any:
        code = cli.main(["graph", op, "combo", *args, "--json"])
        output = capsys.readouterr()
        assert (code != 0) == refused, output
        return None if refused else json.loads(output.out)

    run("init", str(repo))
    a = Path(run("visit", "A", "base")["path"])
    (a / "A").write_text("first")
    rules = a / "build" / "V1-J1" / "rules.md"
    rules.parent.mkdir(parents=True)
    rules.write_text("four methods")
    run("work", "V1", AGENT, "register")
    rules.write_text("stale")
    assert json.loads(run("show")["jobs"]["J1"]["attachments"]) == {
        "rules.md": "four methods"
    }
    parent = run("verify", "V1", AGENT, "review A")
    b = Path(run("visit", "B", "second")["path"])
    (b / "B").write_text("original")
    other = run("verify", "V2", AGENT, "review B")
    c = Path(run("visit", "C", "reference")["path"])
    (c / "C").write_text("context")
    run("verify", "V3", AGENT, "review C")
    edge = ("edge", "V2", "AB", "test pair", "selected")
    run(*edge, "--parent-jobs", "J99", refused=True)
    run(*edge, "--source-events", "999999", refused=True)
    run(
        *edge,
        "--origin",
        "joint",
        "--mechanism",
        "combination",
        "--source-events",
        "1",
        "--parent-jobs",
        "J1,J3",
        "--falsification",
        "regression",
    )
    run("decide", "E1", "selected", "reviewed")
    visit = ("visit", "AB", "adapt B", "--via", "E1", "--from-job", "J2", "--inputs")
    for bad in ("adapt:J1", "adapt:J2", "adapt:J3,apply:J3", "adapt:J5", "apply:V2"):
        run(*visit, bad, refused=True)
    fork = run(*visit, "adapt:J3,reference:J4")
    assert fork["visit"] == "V4"
    assert fork["base"] == parent["candidate"]
    assert json.loads(fork["inputs"])[0]["candidate"] == other["candidate"]
    assert not (Path(fork["path"]) / "B").exists()
    state = run("status")
    assert [r["mode"] for r in state["lineage"]] == ["inherit", "adapt", "reference"]
    assert all("review_job" not in link for link in state["lineage"])
    assert state["edges"]["E1"]["origin"] == "joint"
    assert state["edges"]["E1"]["by"] == "human"
    (Path(fork["path"]) / "B").write_text("adapted")
    child = run("verify", "V4", AGENT, "review combo")
    links = run("show")["lineage"]
    assert links == run("status")["lineage"]
    assert all(link["child"] == "V4" for link in links)
    assert links[1]["review_job"] == child["job"]
    assert links[1]["result"] == child["candidate"]
    assert links[1]["parent"] == "V2"
    assert "review_job" not in links[2]
    assert run("summary")["origins"] == {"joint": 1}
    assert run("summary")["mechanisms"] == {"combination": 1}
    metrics = run("metrics")["records"]
    assert metrics["J1"]["skills"] == {"measure": "alternate the baseline"}
    assert metrics["J5"]["assessment"]["speed"] == "gain"
    assert metrics["J5"]["samples"][0]["scope"] == "graph"
    schemas = Path(__file__).resolve().parents[3] / "prot" / "daemon" / "schemas"
    for name, body in (
        ("graph-measurement", json.loads(child["measurement"])),
        (
            "research-result",
            json.loads(run("show")["jobs"]["J1"]["report"]) | {"proposals": []},
        ),
    ):
        schema = json.loads((schemas / f"{name}.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        validator: Any = Draft202012Validator(schema)
        validator.validate(body)
    validator = Draft202012Validator(
        json.loads((schemas / "graph-event.schema.json").read_text())
    )
    for event in run("history")["events"]:
        validator.validate(event)
    for number, mode in enumerate(("link", "long", "directory"), 6):
        visit_id = run("visit", mode, "invalid file")
        path = Path(visit_id["path"]) / "build" / f"{visit_id['visit']}-J{number}"
        path.parent.mkdir()
        if mode == "directory":
            path.symlink_to(rules.parent)
        else:
            path.mkdir()
            if mode == "link":
                (path / "rules.md").symlink_to(rules)
            else:
                (path / "rules.md").write_bytes(b"a" * 8193)
        run("work", visit_id["visit"], AGENT, "register", refused=True)
        failed = run("status")["jobs"][f"J{number}"]
        assert failed["status"] == "failed"
        assert "attachments" not in failed
