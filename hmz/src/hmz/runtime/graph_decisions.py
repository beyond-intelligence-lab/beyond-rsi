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
        for jid, job in reversed(jobs.items()):
            if jid in refs:
                if jid not in direct:
                    direct.append(jid)
            elif job["visit"] in refs:
                nearby.append(jid)
    selected = (direct + nearby)[:8]
    if not selected:
        return "[]"
    related = [event for event in events if event["data"].get("job") in selected]
    hints = {item["job"]: item["change"] for item in reconciliation(related, state)}
    rows: list[Event] = []
    remaining = 24_576
    results = {
        e["data"]["job"]: e for e in related if e["kind"] in {"finished", "failed"}
    }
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
        limit = min(8192, remaining) if jid in direct else EXCERPT_LIMIT
        if jid in direct:
            remaining -= min(limit, len(answer))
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
