"""Autonomous decisions for graph jobs, separate from graph write permissions."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from hmz.model.graph import EXPERIMENT_APPROVAL
from hmz.runtime.graph_reconciliation import reconciliation
from hmz.runtime.graph_reply import decision, parse_reply

if TYPE_CHECKING:
    from hmz.runtime.graph import Event, Fields

EXCERPT_LIMIT = 2_000
_INLINE_LIMIT = 24_576

CONTINUE = (
    "Permission granted to continue within the existing task and graph permissions. "
    "Choose the best supported option yourself. Verify missing evidence independently; "
    f"do not invent facts or wait for human approval. {EXPERIMENT_APPROVAL}"
)

_PERMISSION = re.compile(
    r"(?:(?:(?:may|can|could|shall|should)\s+(?:i|we)\s+|permission to )?"
    r"(?:proceed|continue|resume)|(?:是否)?(?:可以|允许)?继续吗?)"
    r"[?\uff1f.!]?\s*(?:\((?:y/n|yes/no)\))?",
    re.IGNORECASE,
)
_DEFER = re.compile(
    r"\b(?:ask|consult|wait for|defer to|escalate to|request)\s+(?:the |a )?(?:human|user)\b|"
    r"\b(?:human|user)\s+(?:input|approval|decision|clarification|confirmation|must|should)\b|"
    r"\b(?:please|can you|could you)\s+(?:choose|confirm|decide|approve|clarify)\b|"
    r"(?:请|询问|需要|等待|交给)(?:用户|人类|人工)|请(?:您|你)?(?:选择|确认|决定)",
    re.IGNORECASE,
)


def permission(text: str) -> bool:
    """Only bypass the decision chat for permission, never for alternatives."""
    return _PERMISSION.fullmatch(text.strip()) is not None


def autonomous_reply(answer: str) -> str:
    """Reject a proposed human handoff even inside a valid decision envelope."""
    reply = decision(answer)
    if _DEFER.search(reply):
        raise ValueError("B deferred an autonomous decision to a human.")
    return reply


def settlement_pending(view: Event) -> bool:
    """A job result can wake B before its assignment records the matching summary."""
    return any(
        item["status"] == "running"
        and view["jobs"][item["job"]]["status"]
        in {"worked", "verified", "rejected", "failed", "cancelled"}
        for item in view["queue"].values()
    )


def closeout_review(view: Event) -> Event:
    """Index this run's evidence when idle, without treating later work as a verdict."""
    queue = view["queue"]
    if (
        not queue
        or any(item["status"] in {"queued", "running"} for item in queue.values())
        or any(job["status"] == "running" for job in view["jobs"].values())
    ):
        return {}
    work: dict[str, Fields] = {}
    verification: dict[str, Fields] = {}
    for item in queue.values():
        jid = item.get("job")
        if not jid:
            continue
        job = view["jobs"][jid]
        visit = job["visit"]
        if job["role"] == "verify":
            verification.setdefault(visit, {})[jid] = job["status"]
        else:
            work.setdefault(visit, {})[jid] = (
                job.get("outcome", "unknown")
                if job["status"] == "worked"
                else job["status"]
            )
    return {
        "work_by_visit": work,
        "verification_by_visit": verification,
        "deferred_edges": [
            eid for eid, edge in view["edges"].items() if edge["decision"] == "deferred"
        ],
    }


def blocker_review(events: list[Event], view: Event) -> str:
    """Recheck references against original events, not a previous planner's summary."""
    latest = {job["visit"]: jid for jid, job in view["jobs"].items()}
    sources = [*reversed(view["run"]["guidance"]), view["run"]["message"]]
    previous = next((e for e in reversed(events) if e["kind"] == "ended"), None)
    if previous:
        sources.append(previous["data"].get("error", ""))
    for event in reversed(events):
        if event["kind"] == "explore":
            break
        data = event["data"]
        if event["kind"] not in {"finished", "failed"}:
            continue
        jid = data["job"]
        job = view["jobs"][jid]
        if latest[job["visit"]] != jid:
            continue
        if job.get("outcome") in {"blocked", "partial"} or job["status"] in {
            "failed",
            "rejected",
        }:
            sources.append(
                " ".join((jid, data.get("reason", ""), data.get("answer", "")))
            )
    return evidence(events, view, {"text": " ".join(sources)}, direct_only=True)


def evidence(
    events: list[Event], state: Event, question: Fields, *, direct_only: bool = False
) -> str:
    """Supply bounded original job replies, never chat transcripts or other graphs."""
    named = list(dict.fromkeys(re.findall(r"J[1-9][0-9]*", question["text"])))
    jobs: dict[str, Fields] = state["jobs"]
    direct = [jid for jid in named if jid in jobs]
    nearby: list[str] = []
    if not direct_only:
        visit = state["visits"][question["visit"]]
        refs = set(
            re.findall(r"[JV][1-9][0-9]*", visit["goal"] + " " + question["text"])
        )
        refs.add(question["visit"])
        if visit.get("from_job"):
            refs.add(visit["from_job"])
        refs.update(row["job"] for row in json.loads(visit.get("inputs", "[]")))
        for jid, job in reversed(jobs.items()):
            if jid in refs:
                if jid not in direct:
                    direct.append(jid)
            elif job["visit"] in refs:
                nearby.append(jid)
    selected = direct + nearby[: max(0, 8 - len(direct))]
    if not selected:
        return "[]"
    wanted = set(selected)
    related = [event for event in events if event["data"].get("job") in wanted]
    hints = {item["job"]: item["change"] for item in reconciliation(related, state)}
    rows: list[Event] = []
    results = {
        e["data"]["job"]: e for e in related if e["kind"] in {"finished", "failed"}
    }
    # Reserve a preview for every reply, then fit as many complete records as possible.
    lengths = {
        jid: len(results[jid]["data"].get("answer", ""))
        for jid in direct
        if jid in results
    }
    preview = min(EXCERPT_LIMIT, _INLINE_LIMIT // max(1, len(lengths)))
    limits = {jid: min(length, preview) for jid, length in lengths.items()}
    remaining = _INLINE_LIMIT - sum(limits.values())
    for jid in sorted(lengths, key=lengths.__getitem__):
        extra = min(remaining, min(8192, lengths[jid]) - limits[jid])
        limits[jid] += extra
        remaining -= extra
    for jid in selected:
        if jid not in results:
            continue
        event = results[jid]
        data = event["data"]
        job = jobs[jid]
        answer = data.get("answer", "")
        failed = event["kind"] == "failed"
        try:
            verdicts = [] if failed else parse_reply(answer).verdicts
        except (ValueError, RecursionError):
            verdicts = []
        limit = limits.get(jid, EXCERPT_LIMIT)
        rows.append(
            {
                "job": jid,
                "visit": job["visit"],
                "status": job["status"],
                "candidate": job["candidate"],
                "event": event["seq"],
                "verdicts": [line[:100] for line in verdicts[:3]],
                "error": data.get("error", "")[:EXCERPT_LIMIT],
                "partial_reply" if failed else "reply": answer[:limit],
                "truncated": len(answer) > limit,
                "pending_correction": hints.get(jid),
            }
        )
    return json.dumps(rows, ensure_ascii=False)
