"""Graph projection, admission and commit-bound verdicts."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from hmz.runtime.flowing.graph_pool import (
    CapacityError,
    DeviceBusyError,
    Pool,
    devices,
    profile,
)
from hmz.runtime.graph import Event, admit, overview, project, verdict
from hmz.runtime.graph_decisions import (
    autonomous_reply,
    blocker_review,
    closeout_review,
    evidence,
    permission,
    settlement_pending,
)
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
        answer=f"Review\nPASS {commit}\n" + "detail " * 200 + "bounded scope",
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
    assert row["reply"] == events[3]["data"]["answer"]
    assert not row["truncated"]
    add("decision", question="Q6", by="B", reply="Verify independently.")
    state = overview(events, project(events), live=False)
    assert state["questions"]["Q6"]["route"] == "closed"
    assert state["queue"]["T1"]["status"] == state["jobs"]["J6"]["status"] == "ready"
    assert state["visits"]["V3"]["status"] == "ready"
    assert state["jobs"]["J5"]["status"] == "rejected"
    assert state["run"]["status"] == "failed"


@pytest.mark.parametrize(
    ("role", "status"),
    [
        ("work", "worked"),
        ("work", "failed"),
        ("verify", "verified"),
        ("verify", "rejected"),
    ],
)
def test_planning_waits_for_assignment_settlement(role: str, status: str) -> None:
    events: list[Event] = []

    def record_event(kind: str, **data: str) -> Event:
        events.append({"seq": len(events) + 1, "kind": kind, "data": data})
        return overview(events, project(events), live=True)

    record_event("init")
    record_event("visit", visit="V6", node="permutations")
    record_event("explore", run="R156", status="running")
    record_event("queued", id="T172", visit="V6", op=role)
    active = record_event(
        "started", assignment="T172", job="J19", visit="V6", role=role, candidate=""
    )
    assert not settlement_pending(active)
    assert not closeout_review(active)
    result = record_event(
        "failed" if status == "failed" else "finished", job="J19", status=status
    )
    assert settlement_pending(result)
    settled = record_event("settled", id="T172", status=status, summary="evidence")
    assert not settlement_pending(settled)
    assert closeout_review(settled)


def test_closeout_keeps_partial_work_distinct_from_later_jobs_and_verdicts() -> None:
    view: Event = {
        "jobs": {
            "J1": {
                "visit": "V1",
                "role": "work",
                "status": "worked",
                "outcome": "partial",
            },
            "J2": {
                "visit": "V1",
                "role": "work",
                "status": "worked",
                "outcome": "success",
            },
            "J3": {
                "visit": "V2",
                "role": "work",
                "status": "worked",
                "outcome": "negative",
            },
            "J4": {"visit": "V2", "role": "verify", "status": "verified"},
            "J5": {"visit": "V3", "role": "work", "status": "worked"},
        },
        "edges": {"E1": {"decision": "deferred"}, "E2": {"decision": "rejected"}},
    }
    view["queue"] = {
        jid: {"job": jid, "status": job["status"]}
        for jid, job in view["jobs"].items()
        if jid != "J5"
    }
    assert closeout_review(view) == {
        "work_by_visit": {
            "V1": {"J1": "partial", "J2": "success"},
            "V2": {"J3": "negative"},
        },
        "verification_by_visit": {"V2": {"J4": "verified"}},
        "deferred_edges": ["E1"],
    }
    view["queue"]["T6"] = {"status": "queued"}
    assert not closeout_review(view)


def test_blocker_review_finds_late_references_even_after_large_replies() -> None:
    jobs: dict[str, Event] = {}
    events: list[Event] = []
    for seq in range(1, 13):
        jid = f"J{seq}"
        jobs[jid] = {"visit": "V1", "role": "work", "candidate": "", "status": "worked"}
        events.append(
            {
                "seq": seq,
                "kind": "finished",
                "data": {
                    "job": jid,
                    "visit": "V1",
                    "status": "worked",
                    "answer": "large" * 2000 if seq < 11 else "original scope",
                },
            }
        )
    jobs["J12"]["outcome"] = "blocked"
    events[-1]["data"]["answer"] = "Unavailable: " + ", ".join(jobs)
    view: Event = {"jobs": jobs, "run": {"message": "Continue", "guidance": []}}
    rows = json.loads(blocker_review(events, view))
    assert {r["job"] for r in rows} == set(jobs)
    assert sum(len(r["reply"]) for r in rows) <= 24576
    assert all(r["reply"] for r in rows)
    assert next(r for r in rows if r["job"] == "J11")["reply"] == "original scope"
    events.extend(
        [
            {"kind": "ended", "seq": 13, "data": {"error": "Missing J11 scope"}},
            {"kind": "explore", "seq": 14, "data": {"message": "Resume"}},
        ]
    )
    [prior] = json.loads(blocker_review(events, view))
    assert prior["reply"] == "original scope"


def test_referenced_replies_are_bounded_and_failures_are_not_verdicts() -> None:
    events: list[Event] = [
        {"seq": 1, "kind": "init", "data": {}},
        {"seq": 2, "kind": "visit", "data": {"visit": "V1", "goal": "Review"}},
    ]
    for job in ("J1", "J2", "J3"):
        data = {"job": job, "visit": "V1", "role": "work", "candidate": ""}
        events.append({"seq": len(events) + 1, "kind": "started", "data": data})
        failed = job == "J2"
        events.append(
            {
                "seq": len(events) + 1,
                "kind": "failed" if failed else "finished",
                "data": {
                    **data,
                    "status": "failed" if failed else "worked",
                    "answer": "PASS abc" if failed else "x" * 10000,
                    "error": "cancelled" if failed else "",
                },
            }
        )
    rows = json.loads(
        evidence(
            events, project(events), {"visit": "V1", "text": "J2/J3"}, direct_only=True
        )
    )
    assert [r["job"] for r in rows] == ["J2", "J3"]
    assert rows[0]["partial_reply"] == "PASS abc"
    assert not rows[0]["verdicts"]
    assert rows[1]["truncated"]
    assert len(rows[1]["reply"]) < 10000
    nearby = json.loads(
        evidence(events, project(events), {"visit": "V1", "text": "J2"})
    )
    excerpt = next(row for row in nearby if row["job"] == "J3")
    assert excerpt["reply"] == "x" * 2000
    assert excerpt["truncated"]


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
    assert "outcome" not in result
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
        {"outcome": "blocked"},
        {"outcome": "partial", "reason": "missing"},
        {"outcome": None},
        {"reason": "unknown"},
        {"proposals": [*proposals, proposals[0]]},
        {"evidence": "  "},
        {"metrics": {"ms": float("inf")}},
        {"metrics": {"ms": True}},
    ):
        with pytest.raises(ValueError, match="validation error"):
            report_fields(
                "HMZ_RESULT: " + json.dumps({**report, **invalid}), job, edges
            )


def test_experiment_outcome_survives_queue_replay() -> None:
    events: list[Event] = []

    def add(kind: str, **data: str) -> None:
        events.append({"seq": len(events) + 1, "kind": kind, "data": data})

    add("init")
    add("visit", visit="V1", node="experiment")
    add("queued", id="T1", visit="V1")
    job = {
        "job": "J1",
        "visit": "V1",
        "role": "work",
        "assignment": "T1",
        "candidate": "",
    }
    add("started", **job)
    report: Event = {
        "finding": "no data",
        "evidence": "log",
        "metrics": {},
        "proposals": [],
        "outcome": "blocked",
        "reason": "missing input",
        "checkpoint": "build",
    }
    fields = report_fields("HMZ_RESULT: " + json.dumps(report), job, {})
    add("finished", job="J1", status="worked", **fields)
    add("settled", id="T1", status="worked")
    state = overview(events, project(events), live=True)
    assert state["jobs"]["J1"]["status"] == "worked"
    assert state["queue"]["T1"]["outcome"] == "blocked"
    assert state["queue"]["T1"]["checkpoint"] == "build"


def test_device_queue_blocks_barging_without_serializing_unrelated_devices() -> None:
    pool = Pool()
    shared = devices({}, "shared:remote:phone")
    exclusive = devices({}, "exclusive:remote:phone")
    pool.acquire("one", {}, shared, owner="graph1/J1")
    pool.acquire("two", {}, shared, owner="graph2/J2")
    pool.enqueue("graph3/T3", exclusive)
    assert "graph1/J1" in pool.blocker("graph3/T3")
    pool.release("one")
    with pytest.raises(DeviceBusyError, match="graph2/J2"):
        pool.acquire("bench", {}, exclusive, owner="graph3/T3")
    pool.release("two")
    with pytest.raises(DeviceBusyError, match="earlier graph3/T3"):
        pool.acquire("new", {}, shared)
    pool.acquire("independent", {}, devices({}, "exclusive:remote:phone2"))
    pool.acquire("bench", {}, exclusive, owner="graph3/T3")
    pool.release("bench")
    pool.acquire("new", {}, shared)


def test_device_queue_survives_reverse_retries_and_withdrawals() -> None:
    pool = Pool()
    requests = {
        str(i): devices({}, ("shared" if i % 4 else "exclusive") + ":remote:lab")
        for i in range(100)
    }
    for owner, claims in requests.items():
        pool.enqueue(owner, claims)
    for i in range(0, 100, 12):
        pool.withdraw(str(i))
        del requests[str(i)]
    while requests:
        batch: list[str] = []
        for owner, claims in reversed(requests.items()):
            try:
                pool.acquire(owner, {}, claims, owner=owner)
            except DeviceBusyError:
                continue
            batch.append(owner)
        assert batch
        assert set(batch) == set(list(requests)[: len(batch)])
        if len(batch) > 1:
            assert all(requests[key]["remote:lab"] == "shared" for key in batch)
        for owner in batch:
            pool.release(owner)
            del requests[owner]


def test_device_writer_keeps_position_during_capacity_pressure() -> None:
    pool = Pool()
    spec = profile({"cpu": "1", "ram": "1"})
    claims = devices(spec, "exclusive:remote:lab")
    with patch("os.process_cpu_count", return_value=1):
        pool.acquire("cpu", spec)
        assert "CPU capacity" in pool.host_blocker(spec)
        pool.enqueue("head", claims)
        with pytest.raises(CapacityError):
            pool.acquire("first", spec, claims, owner="head")
        pool.release("cpu")
        assert not pool.host_blocker(spec)
        with pytest.raises(DeviceBusyError, match="earlier head"):
            pool.acquire("later", spec, devices(spec, "shared:remote:lab"))
        pool.acquire("first", spec, claims, owner="head")
        pool.release("first")
        with pytest.raises(ValueError, match="exceeds host"):
            pool.acquire("impossible", profile({"cpu": "2"}), claims)
        pool.acquire("later", spec, claims)


def test_command_can_finish_when_parent_occupies_last_cpu() -> None:
    pool = Pool()
    spec = profile({"cpu": "1", "ram": "1"})
    claims = devices(spec, "exclusive:remote:phone")
    with patch("os.process_cpu_count", return_value=1):
        pool.acquire("parent", spec, devices(spec, "on-demand"))
        pool.enqueue("next", claims, spec)
        pool.enqueue("child", claims, spec, command=True)
        assert not pool.blocker("child", command=True)
        pool.acquire("child", spec, claims, owner="child", command=True)
        pool.release("child")
        pool.release("parent")
        with pytest.raises(DeviceBusyError, match="earlier next"):
            pool.acquire("late", spec, claims, owner="late", command=True)
        pool.acquire("next", spec, claims, owner="next")


def test_device_groups_are_atomic_and_subresources_are_hierarchical() -> None:
    pool = Pool()
    pool.acquire("core", {}, devices({}, "exclusive:xpu:npu/core/1"))
    pool.acquire("other", {}, devices({}, "exclusive:xpu:npu/core/10"))
    with pytest.raises(DeviceBusyError):
        pool.acquire("both", {}, devices({}, "exclusive:remote:lab,shared:xpu:npu"))
    pool.acquire("lab", {}, devices({}, "exclusive:remote:lab"))
    with pytest.raises(DeviceBusyError):
        pool.acquire("part", {}, devices({}, "shared:xpu:npu/core/1/lane"))
    for bad in (
        "shared:remote:lab/0",
        "shared:xpu:.",
        "read:gpu:0",
        "shared:xpu:0,exclusive:xpu:0/a",
    ):
        with pytest.raises(ValueError, match=r"Expected|Overlapping"):
            devices({}, bad)


def test_any_gpu_spreads_jobs_and_wakes_on_first_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    output = "0, GPU-a, 1024, 535\n1, GPU-b, 1024, 535\n2, GPU-c, 1024, 535"
    pool = Pool()
    with patch(
        "subprocess.run", return_value=subprocess.CompletedProcess([], 0, output)
    ):
        spec = profile({"gpu": "0,1", "ram": "1"})
        readers = devices(spec, "shared:gpu:any")
        assert pool.acquire("a", spec, readers) == {"gpu:GPU-a": "shared"}
        assert pool.acquire("b", spec, readers) == {"gpu:GPU-b": "shared"}
        writer = devices(spec, "exclusive:gpu:any")
        pool.enqueue("next", writer, spec)
        assert pool.blocker("next")
        with pytest.raises(DeviceBusyError):
            pool.acquire("c", spec, writer, owner="next")
        pool.release("b")
        assert not pool.blocker("next")
        assert pool.acquire("c", spec, writer, owner="next") == {
            "gpu:GPU-b": "exclusive"
        }
        with pytest.raises(ValueError, match="outside"):
            devices({}, "shared:gpu:any")


def test_fixed_grant_limits_commands_and_balances_eligible_gpus() -> None:
    spec = {"gpu": "GPU-red,GPU-green,GPU-blue"}
    grant = devices(spec, "exclusive:gpu:GPU-blue,shared:gpu:GPU-green,shared:xpu:chip")
    pool = Pool(grant=grant)
    readers = devices(spec, "shared:gpu:any")
    pool.enqueue("first", readers, spec, command=True)
    assert pool.acquire("a", spec, readers, owner="first", command=True) == {
        "gpu:GPU-green": "shared"
    }
    assert pool.acquire("b", spec, readers, command=True) == {"gpu:GPU-blue": "shared"}
    pool.release("b")
    assert pool.acquire(
        "c", spec, devices(spec, "exclusive:gpu:any"), command=True
    ) == {"gpu:GPU-blue": "exclusive"}
    pool.acquire("part", spec, devices(spec, "shared:xpu:chip/group/7"), command=True)
    for request in (
        "exclusive:xpu:chip/group/7",
        "shared:gpu:GPU-red",
        "shared:xpu:chip2",
    ):
        with pytest.raises(ValueError, match="outside job lease"):
            pool.acquire("denied", spec, devices(spec, request), command=True)


def test_any_gpu_waits_for_memory_when_other_gpu_is_reserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    inventory = subprocess.CompletedProcess(
        [], 0, "0, GPU-a, 1024, 535\n1, GPU-b, 1024, 535"
    )
    pool = Pool()
    with patch("subprocess.run", return_value=inventory):
        spec = profile({"gpu": "0,1", "vram": "512", "ram": "1"})
        pool.enqueue("first", devices(spec, "exclusive:gpu:GPU-a"), spec)
        claims = devices(spec, "exclusive:gpu:any")
        pool.enqueue("next", claims, spec)
        inventory.stdout = "0, GPU-a, 1024, 535\n1, GPU-b, 128, 535"
        assert not pool.blocker("next")
        with pytest.raises(CapacityError, match="GPU memory"):
            pool.acquire("job", spec, claims, owner="next")


def test_multigpu_visibility_and_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    output = "0, GPU-x, 1024, 535\n1, GPU-y, 1024, 535\n2, GPU-z, 1024, 535"
    pool = Pool()
    with patch(
        "subprocess.run", return_value=subprocess.CompletedProcess([], 0, output)
    ):
        spec = profile({"gpu": "0,1", "ram": "1"})
        with pytest.raises(ValueError, match="outside"):
            devices(spec, "shared:gpu:2")
        with pytest.raises(ValueError, match="Overlapping"):
            devices(spec, "shared:gpu:0,shared:gpu:GPU-x")
        pool.acquire("gpu0", spec, devices(spec, "shared:gpu:0"))
        with pytest.raises(DeviceBusyError):
            pool.acquire("bench", spec, devices(spec, "exclusive:gpu:GPU-x"))
        pool.release("gpu0")
        pool.acquire("core", spec, devices(spec, "exclusive:gpu:1/core/2"))
        assert (pool.overrides("core") or {})["CUDA_VISIBLE_DEVICES"] == "GPU-y"
        with pytest.raises(DeviceBusyError):
            pool.acquire("legacy", spec)
        pool.release("core")
    with patch("subprocess.run", side_effect=AssertionError("CPU-only job probed GPU")):
        pool.acquire("build", spec, devices(spec, "none"))
        assert (pool.overrides("build") or {})["CUDA_VISIBLE_DEVICES"] == ""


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


@pytest.mark.parametrize(
    ("mode", "expected"), [({}, 4), ({"counting": "decisions"}, 2)]
)
def test_decision_budget_preserves_legacy_replay(
    mode: dict[str, str], expected: int
) -> None:
    events: list[Event] = [
        {
            "seq": 1,
            "kind": "explore",
            "data": {"run": "R1", "status": "running", **mode},
        }
    ]
    for op in ("wait", "superseded", "work", "invalid"):
        events.append({"seq": len(events) + 1, "kind": "plan", "data": {"op": op}})
    assert overview(events, project(events), live=True)["run"]["steps"] == expected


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


def test_paired_evidence_binds_build_and_rejects_unsupported_claims() -> None:
    job = {"candidate": "child", "base": "parent"}
    build = {
        "revision": "child",
        "parent": "parent",
        "device": "phone",
        "input": "tokens",
        "binary": "b",
        "baseline_binary": "a",
    }
    row = {
        "scope": "op",
        "shape": "T64",
        "mask": "full",
        "mode": "replay",
        "repeats": 5,
        "baseline_ms": 12,
        "candidate_ms": 10,
    }
    assessment = {"precision": "pass", "speed": "gain", "promotion": "recommend"}
    data = {
        "protocol": "paired",
        "evidence": "results",
        "metrics": {"ms": 10},
        "build": build,
        "samples": [row],
        "assessment": assessment,
    }
    visit = {"inputs": json.dumps([{"job": "J1", "mode": "reference"}])}

    def measured(**changes: object) -> Event:
        result = measurement_fields(
            "HMZ_MEASURE: " + json.dumps({**data, **changes}), job, visit
        )
        return json.loads(result["measurement"])

    assert measured()["assessment"] == assessment
    job["devices"] = "on-demand"
    job["commands"] = json.dumps([{"devices": "shared:remote:phone", "exit_code": 0}])
    with pytest.raises(ValueError, match="exclusive lease"):
        measured()
    job["commands"] = json.dumps(
        [{"devices": "exclusive:remote:phone", "exit_code": 0}]
    )
    assert measured()["assessment"] == assessment
    for changes in (
        {"samples": [{**row, "mode": "trace"}]},
        {"build": {**build, "parent": "different"}},
        {"build": {**build, "revision": "other"}},
        {"assessment": {**assessment, "precision": "unknown"}},
        {"assessment": {**assessment, "speed": "neutral"}},
        {"samples": [row, {**row, "shape": "T128", "candidate_ms": 14}]},
        {"samples": [{**row, "repeats": 0}]},
        {"samples": [{**row, "candidate_ms": float("inf")}]},
        {"contributions": {"J1": "claim from reference"}},
        {"contributions": {"J0": "invalid"}},
        {"skills": None},
    ):
        with pytest.raises(ValueError, match=r"validation|differs|declared"):
            measured(**changes)
    assert (
        measured(assessment={**assessment, "speed": "neutral", "promotion": "hold"})[
            "assessment"
        ]["promotion"]
        == "hold"
    )


def test_report_artifact_ids_must_be_unique_and_confined() -> None:
    for names in (
        ["../file.md"],
        ["/tmp/file.md"],
        [".env"],
        ["a.md", "a.md"],
        ["a.py"],
        ["a/b.md"],
    ):
        body: dict[str, object] = {
            "finding": "measured",
            "evidence": "report",
            "metrics": {},
            "proposals": [],
            "artifacts": names,
        }
        with pytest.raises(ValueError, match="validation"):
            report_fields(
                "HMZ_RESULT: " + json.dumps(body), {"job": "J1", "visit": "V1"}, {}
            )
