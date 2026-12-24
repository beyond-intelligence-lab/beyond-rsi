"""Derive corrections from immutable job replies, never from client-supplied results."""

from __future__ import annotations

import json
import re

from hmz.runtime.graph import Event, Fields, verdict
from hmz.runtime.graph_reply import RESULT, check_completion, parse_reply
from hmz.runtime.graph_research import measurement_fields, report_fields


def _changes(data: Fields, job: Fields, state: Event, latest: str) -> Fields:
    answer = data["answer"]
    if data["status"] in {"failed", "cancelled"}:
        return {"change": "inspect", "reason": data["error"]}
    check_completion(answer)
    if data.get("visit") != job["visit"] or data["status"] != job["status"]:
        raise ValueError("Original job and result disagree.")
    if job["role"] == "work":
        if "report" in job or f"{RESULT}:" not in answer:
            return {}
        report = report_fields(answer, job, state["edges"])
        if report and "artifacts" in json.loads(report["report"]):
            raise ValueError(
                "Cannot reconstruct historical attachments from mutable files."
            )
        if report and job["status"] == "worked":
            return {"change": "report", **report}
        return {}

    candidate = job["candidate"]
    reply = parse_reply(answer)
    measured = measurement_fields(reply, job, state["visits"][job["visit"]])
    status = verdict(candidate, reply)
    if status != job["status"] and status != "verified":
        raise ValueError("Recorded verification conflicts with the original reply.")
    if "measurement" in job:
        if job["measurement"] != measured.get("measurement"):
            raise ValueError("Recorded measurement conflicts with the original reply.")
        measured = {}
    if status == job["status"] and not measured:
        return {}
    visit = state["visits"][job["visit"]]
    if (
        job["role"] != "verify"
        or job["status"] not in {"rejected", "verified"}
        or latest != job["job"]
        or visit.get("storage") == "archived"
        or visit["status"] != job["status"]
        or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", candidate)
        or candidate != data.get("candidate")
        or candidate != visit.get("candidate")
    ):
        raise ValueError("Verification is no longer current or the candidate differs.")
    if status != job["status"]:
        return {
            "change": "verify",
            "candidate": candidate,
            "status": status,
            **measured,
        }
    return {"change": "measurement", "candidate": candidate, **measured}


def reconciliation(events: list[Event], state: Event) -> list[Fields]:
    """Return one preview per missed result, or an inspection-only discrepancy."""
    jobs: dict[str, Fields] = state["jobs"]
    latest = {job["visit"]: jid for jid, job in jobs.items()}
    corrected = {e["data"]["source"] for e in events if e["kind"] == "reconciled"}
    items: list[Fields] = []
    for event in events:
        data: Fields = event["data"]
        source = str(event["seq"])
        if (
            event["kind"] not in {"finished", "failed"}
            or not data.get("answer")
            or source in corrected
        ):
            continue
        job = jobs[data["job"]]
        visit = job["visit"]
        try:
            changes = _changes(data, job, state, latest[visit])
        except (ValueError, RecursionError) as error:
            changes = {"change": "inspect", "reason": str(error)}
        if changes:
            items.append(
                {"job": data["job"], "visit": visit, "source": source, **changes}
            )
    return items
