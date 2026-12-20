"""Graph projection, admission and commit-bound verdicts."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from hmz.runtime.graph import Event, admit, overview, project, verdict
from hmz.runtime.graph_decisions import autonomous_reply, evidence, permission
from hmz.runtime.graph_pool import Pool, profile
from hmz.runtime.graph_reconciliation import reconciliation
from hmz.runtime.graph_reply import decision, record
from hmz.runtime.graph_research import measurement_fields, report_fields


def test_permission_does_not_choose_between_alternatives() -> None:
    assert permission("May I continue? (Y/N)")
    assert permission("是否允许继续?")
    assert not permission("May I choose FP32 or FP64?")
    assert not permission("How can I verify this?")
    assert not permission("Should I use A/B?")
    assert not permission("可以用 A 还是 B?")
    assert not permission("May I proceed? Compare the two possible paths first.")
    assert not permission("Can I assume the missing input is zero?")
    assert not permission("是否可以继续? 请先判断依赖是否满足。")
    with pytest.raises(ValueError, match="deferred"):
        autonomous_reply("HMZ_ANSWER: 需要人工确认")


def test_legacy_autonomous_question_uses_original_verdict_and_closes_queue() -> None:
    events: list[Event] = []

    def add(kind: str, **data: str) -> None:
        events.append({"seq": len(events) + 1, "kind": kind, "data": data})

    commit = "a" * 40
    add("init")
    add("visit", visit="V2", node="baseline")
    add("started", job="J5", visit="V2", role="verify", candidate=commit)
    add(
        "finished",
        job="J5",
        visit="V2",
        status="rejected",
        candidate=commit,
        answer=f"Review\nPASS {commit}",
    )
    add("explore", run="R1", status="running")
    add("visit", visit="V3", node="check", goal="Review evidence")
    add("queued", id="T1", visit="V3")
    add("started", job="J6", visit="V3", role="work", candidate="", assignment="T1")
    add(
        "question",
        job="J6",
        question="Q6",
        visit="V3",
        text="Why was J5 rejected?",
        status="waiting",
        policy="b-only",
        route="B",
    )
    add("blocked", question="Q6", route="B", error="B abstained.")
    add("settled", id="T1", status="waiting")
    add("ended", status="failed")
    state = project(events)
    [row] = json.loads(evidence(events, state, state["questions"]["Q6"]))
    assert row["verdicts"] == [f"PASS {commit}"]
    assert row["pending_correction"] == "verify"
    add("decision", question="Q6", by="B", reply="Verify independently.")
    state = overview(events, project(events), live=False)
    assert state["questions"]["Q6"]["route"] == "closed"
    assert state["queue"]["T1"]["status"] == state["jobs"]["J6"]["status"] == "ready"
    assert state["visits"]["V3"]["status"] == "ready"
    assert state["jobs"]["J5"]["status"] == "rejected"
    assert state["run"]["status"] == "failed"


@pytest.mark.parametrize("prefix", ["PASS abc", "HMZ_ASK: continue?", "HMZ_RESULT: {}"])
def test_cancellation_overrides_partial_records(prefix: str) -> None:
    for notice in ("Info: Operation cancelled by user", "Operation canceled by user."):
        with pytest.raises(ValueError, match="cancelled"):
            record(f"{prefix}\n{notice}\n")
    notice = "Info: Operation cancelled by user"
    for example in (f"> {notice}", f"```text\n{notice}\n```", f"{notice}\nRecovered"):
        assert verdict("abc", f"PASS abc\n\n{example}") == "verified"


def test_legacy_cancelled_job_is_inspection_only() -> None:
    row = {"job": "J9", "visit": "V4", "role": "work", "status": "worked"}
    events: list[Event] = [
        {
            "kind": "finished",
            "seq": 42,
            "data": {**row, "answer": "Progress\nInfo: Operation cancelled by user"},
        }
    ]
    state = {"jobs": {"J9": row}}
    [item] = reconciliation(events, state)
    assert item["change"] == "inspect"
    assert "cancelled" in item["reason"]
    assert row["status"] == "worked"


def test_measurement_must_be_one_complete_record() -> None:
    assert measurement_fields("PASS abc\nordinary review") == {}
    marker = 'HMZ_MEASURE: {"protocol":"v1","metrics":{"ms":2},"evidence":"trace"}'
    assert "measurement" in measurement_fields(f"Review\nPASS abc\n{marker}\nDetails")
    for item in (
        marker + "\n" + marker,
        marker + '\n\n{"metrics":{"ms":900}}',
        marker + " extra",
        marker.replace("2", "NaN"),
    ):
        with pytest.raises(ValueError, match=r"measurement|validation error"):
            measurement_fields("PASS abc\n" + item)


@pytest.mark.parametrize("separator", [" ", "\n"])
def test_measurement_fence_cannot_hide_a_conflict(separator: str) -> None:
    answer = (
        f"PASS abc\nHMZ_MEASURE:{separator}```json\n"
        '{"protocol":"v1","metrics":{"ms":2},"evidence":"trace"}\n```'
    )
    assert "measurement" in measurement_fields(answer)
    assert verdict("abc", answer) == "verified"
    assert verdict("abc", answer + "\nFAIL: regression") == "rejected"
    with pytest.raises(ValueError, match="Expected one"):
        measurement_fields(answer + "\nHMZ_MEASURE: {}")
    with pytest.raises(ValueError, match="only one"):
        measurement_fields(answer + "\n{}")


def test_inline_code_cannot_decide_or_hide_the_next_verdict() -> None:
    example = "Example: ``one ` tick\nPASS abc\nHMZ_ANSWER: yes\n``"
    assert verdict("abc", example) == "rejected"
    assert record(example) == ("", "")
    assert verdict("abc", example + "\nPASS abc") == "verified"
    assert verdict("abc", "PASS abc\n`example\nFAIL\n`") == "verified"


@pytest.mark.parametrize(
    "answer", ["ABSTAIN: unsure", "HMZ_ANSWER: abstain\nNeed human input."]
)
def test_explained_abstention_is_not_a_decision(answer: str) -> None:
    with pytest.raises(ValueError, match="abstained"):
        decision(answer)


def test_decisions_skip_examples_and_refuse_conflicts() -> None:
    assert record("> HMZ_ASK: old\n\nProgress\nHMZ_ASK: precision?") == (
        "ASK",
        "precision?",
    )
    assert record("```text\nHMZ_ANSWER: example\n```\nHMZ_ANSWER: FP32") == (
        "ANSWER",
        "FP32",
    )
    for answer in (
        "HMZ_ANSWER: a\nHMZ_ANSWER: b",
        "PASS abc\nHMZ_ASK: which?",
        "HMZ_ASK: a\nHMZ_RESULT: {}",
    ):
        with pytest.raises(ValueError, match="Expected one"):
            record(answer)


def test_research_reports_are_bounded_and_deduplicated() -> None:
    job = {"visit": "V1", "job": "J2"}
    proposals = [
        {
            "target": t,
            "hypothesis": "traffic",
            "gain": "1ms",
            "cost": "1 run",
            "falsification": "slower",
        }
        for t in ("fusion", " FUSION ", "split", "batch")
    ]
    report = {
        "finding": "slow",
        "evidence": "trace",
        "metrics": {"ms": 0},
        "proposals": proposals,
    }
    edges = {"E1": {"source": "V1", "target": "split"}}
    result = report_fields("HMZ_RESULT: " + json.dumps(report), job, edges)
    wrapped = (
        "Progress\nHMZ_RESULT:\n```json\n"
        + json.dumps(report, indent=2)
        + "\n```\nNotes"
    )
    assert report_fields(wrapped, job, edges) == result
    assert report_fields("> HMZ_RESULT: {}", job, edges) == {}
    with pytest.raises(ValueError, match="Duplicate"):
        report_fields('HMZ_RESULT: {"metrics":{}, "metrics":{}}', job, edges)
    assert json.loads(result["report"])["metrics"] == {"ms": 0}
    assert [
        (e["edge"], e["target"], e["decision"]) for e in json.loads(result["proposals"])
    ] == [("E2", "fusion", "deferred"), ("E3", "batch", "deferred")]
    for invalid in (
        {"proposals": [*proposals, proposals[0]]},
        {"evidence": "  "},
        {"metrics": {"ms": float("inf")}},
        {"metrics": {"ms": True}},
    ):
        with pytest.raises(ValueError, match="validation error"):
            report_fields(
                "HMZ_RESULT: " + json.dumps({**report, **invalid}), job, edges
            )


def test_exclusive_gpu_and_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    pool = Pool()
    nvcc = tmp_path / "bin/nvcc"
    nvcc.parent.mkdir()
    nvcc.touch(mode=0o755)
    lib = tmp_path / "lib64/libcublas.so"
    lib.parent.mkdir()
    lib.touch()
    result = subprocess.CompletedProcess(["nvidia-smi"], 0, "0, GPU-x, 1024, 535")
    with patch("subprocess.run", return_value=result):
        spec = profile({"gpu": "0", "cuda": str(tmp_path), "ram": "1"})
        with pytest.raises(ValueError, match="free GPU"):
            profile({"gpu": "0", "vram": "2048"})
        pool.acquire("work", spec)
        env = pool.overrides("work")
        assert env
        assert env["CUDA_VISIBLE_DEVICES"] == "GPU-x"
        assert env["NVIDIA_TF32_OVERRIDE"] == "0"
        assert "CUDA_VISIBLE_DEVICES" not in os.environ
        with pytest.raises(ValueError, match="GPU busy"):
            pool.acquire("other", profile({"gpu": "GPU-x", "ram": "1"}))
        pool.release("work")
        pool.acquire("verify", spec)
        pool.release("verify")
        lib.write_text("updated")
        with pytest.raises(ValueError, match="changed"):
            pool.acquire("retry", spec)


@pytest.mark.parametrize(
    "conflict", ["published", "archive", "later", "candidate", "verdict"]
)
def test_reconciliation_never_promotes_conflicting_evidence(conflict: str) -> None:
    commit = "a" * 40
    job = {"job": "J1", "visit": "V1", "candidate": commit, "role": "verify"}
    result = {**job, "status": "rejected", "answer": f"Review\nPASS {commit}"}
    events: list[Event] = [
        {"seq": 1, "kind": "init", "data": {}},
        {"seq": 2, "kind": "visit", "data": {"visit": "V1"}},
        {"seq": 3, "kind": "started", "data": job},
        {"seq": 4, "kind": "finished", "data": result},
    ]
    if conflict == "candidate":
        result["candidate"] = "b" * 40
    elif conflict == "verdict":
        result.update(status="verified", answer=f"PASS {commit}\n**FAIL**")
    elif conflict == "later":
        events.extend(
            [
                {"seq": 5, "kind": "started", "data": {**job, "job": "J2"}},
                {
                    "seq": 6,
                    "kind": "finished",
                    "data": {**result, "job": "J2", "answer": "FAIL"},
                },
            ]
        )
    else:
        events.append(
            {"seq": 5, "kind": conflict, "data": {"visit": "V1", "storage": "archived"}}
        )
    [item] = reconciliation(events, project(events))
    assert item["change"] == "inspect"
    assert item["job"] == "J1"


def test_reconcile_measurement_without_reopening_a_job() -> None:
    commit = "a" * 40
    job = {"job": "J1", "visit": "V1", "candidate": commit, "role": "verify"}
    answer = (
        f"PASS {commit}\n"
        'HMZ_MEASURE: {"protocol":"p","evidence":"trace","metrics":{"ms":4}}'
    )
    events: list[Event] = [
        {"seq": 1, "kind": "init", "data": {}},
        {"seq": 2, "kind": "visit", "data": {"visit": "V1"}},
        {"seq": 3, "kind": "started", "data": job},
        {
            "seq": 4,
            "kind": "finished",
            "data": {**job, "status": "verified", "answer": answer},
        },
    ]
    [item] = reconciliation(events, project(events))
    assert item["change"] == "measurement"
    events.append({"seq": 5, "kind": "reconciled", "data": item})
    state = project(events)
    assert state["visits"]["V1"]["status"] == "verified"
    assert json.loads(state["jobs"]["J1"]["measurement"])["metrics"] == {"ms": 4}
    assert reconciliation(events, state) == []


def test_nested_branch_holds_and_interrupted_queue() -> None:
    events: list[Event] = []

    def record(kind: str, **data: str) -> None:
        events.append({"seq": len(events) + 1, "kind": kind, "data": data})

    record("init")
    record("visit", visit="V1", node="N")
    record("edge", edge="E1", source="V1", decision="deferred")
    record("edge", edge="E2", source="E1", decision="selected")
    record("visit", visit="V2", node="N", via="E2")
    record("pause", visit="V1")
    assert project(events)["visits"]["V2"]["held"] == "V1"
    record("pause", visit="V2")
    record("resume", visit="V1")
    assert project(events)["visits"]["V2"]["held"] == "V2"
    record("explore", run="R8", status="running")
    record("queued", id="T9", visit="V2")
    record("draining", status="draining", target="failed", reason="invalid plans")
    assert overview(events, project(events), live=True)["run"]["status"] == "draining"
    state = overview(events, project(events), live=False)
    assert state["nodes"] == {"N": ["V1", "V2"]}
    assert state["run"]["status"] == state["queue"]["T9"]["status"] == "interrupted"


def test_concurrency_and_replay() -> None:
    events: list[Event] = [
        {"seq": 1, "kind": "init", "data": {}},
        {"seq": 2, "kind": "visit", "data": {"visit": "V1"}},
        {"seq": 3, "kind": "visit", "data": {"visit": "V2"}},
        {
            "seq": 4,
            "kind": "started",
            "data": {
                "job": "J1",
                "role": "work",
                "visit": "V1",
                "lock": "gpu",
                "candidate": "",
            },
        },
    ]
    active = project(events)
    assert admit(active, "V1", "work", "cpu")["visit"] == "V1"
    with pytest.raises(ValueError, match="busy"):
        admit(active, "V2", "work", "gpu")
    with pytest.raises(ValueError, match="exclusive"):
        admit(active, "V1", "verify", "")
    events.append(
        {"seq": 5, "kind": "failed", "data": {"job": "J1", "status": "failed"}}
    )
    assert admit(project(events), "V2", "work", "gpu")["visit"] == "V2"
    assert active["jobs"]["J1"]["status"] == "running"
    with pytest.raises(ValueError, match="Incomplete"):
        project(events[1:])


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "PASS",
        "PASS old",
        "FAIL\nPASS new",
        "PASS new-ish",
        "PASS new\nFAIL: regression",
        "PASS new\n\nFAIL\n---\nRegression",
        "PASS new\n\nFAIL\n===",
        "PASS new\n**FAIL**: regression",
        "PASS new\n**FAIL: regression**",
        "PASS new\n\n# FAIL",
        "PASS new\n### _FAIL_: regression",
        "**PASS new**",
        "# PASS new",
        "PASS new\nPASS new",
        "PASS old\nPASS new",
        "> PASS new",
        "```\nPASS new\n```",
        "    PASS new",
        "Example: PASS new",
    ],
)
def test_no_implicit_acceptance(reply: str) -> None:
    assert verdict("new", reply) == "rejected"
    assert verdict("new", "PASS new\nproof") == "verified"
    assert verdict("new", "Checking evidence.\nPASS new\nproof") == "verified"
