"""Proposal attribution and immutable Visit dependencies."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.runtime.graph import Event, Fields

_LIST_LIMIT = 256
_TEST_LIMIT = 1024
_FIELDS = {
    "origin": r"user|operator|B|worker|joint",
    "mechanism": r"new|combination|tuning|measurement",
    "source_events": r"[1-9][0-9]*(?:,[1-9][0-9]*){0,15}",
    "parent_jobs": r"J[1-9][0-9]*(?:,J[1-9][0-9]*){0,15}",
}
_INPUTS = r"(?:apply|adapt|reference):J[1-9][0-9]*"


def attribution(params: Mapping[str, object], state: Event) -> Fields:
    """Validate references at edge creation. Later decisions only update by/reason."""
    result: Fields = {}
    for key, pattern in _FIELDS.items():
        if key not in params:
            continue
        value = params[key]
        if (
            not isinstance(value, str)
            or len(value) > _LIST_LIMIT
            or not re.fullmatch(pattern, value)
        ):
            raise ValueError(f"Invalid {key}.")
        items = value.split(",")
        if len(items) != len(set(items)):
            raise ValueError(f"Duplicate {key}.")
        if key == "source_events" and any(int(n) > state["revision"] for n in items):
            raise ValueError("Expected earlier events in this graph.")
        if key == "parent_jobs":
            for jid in items:
                job = state["jobs"].get(jid, {})
                if job.get("status") not in {"worked", "verified", "rejected"} or not (
                    job.get("measurement") or job.get("report")
                ):
                    raise ValueError("Expected completed parent jobs with evidence.")
        result[key] = value
    if "falsification" in params:
        test = params["falsification"]
        if not isinstance(test, str) or not test.strip() or len(test) > _TEST_LIMIT:
            raise ValueError("Expected a failure criterion within 1024 characters.")
        result["falsification"] = test
    return result


def freeze_inputs(state: Event, value: object, base: str) -> str:
    """Resolve against earlier completed reviews only, before creating the child."""
    if (
        not isinstance(value, str)
        or len(value) > _LIST_LIMIT
        or not re.fullmatch(rf"{_INPUTS}(?:,{_INPUTS}){{0,7}}", value)
    ):
        raise ValueError(
            "Use up to eight apply:JOB, adapt:JOB or reference:JOB inputs."
        )
    seen = {base}
    inputs: list[Fields] = []
    for entry in value.split(","):
        mode, jid = entry.split(":")
        job = state["jobs"].get(jid, {})
        candidate = job.get("candidate")
        if (
            job.get("role") != "verify"
            or job.get("status") not in {"verified", "rejected"}
            or job.get("visit") not in state["visits"]
            or not candidate
            or candidate in seen
        ):
            raise ValueError(
                f"Expected a distinct earlier verification candidate for {jid}."
            )
        seen.add(candidate)
        inputs.append(
            {"job": jid, "visit": job["visit"], "candidate": candidate, "mode": mode}
        )
    return json.dumps(inputs)


def lineage(state: Event) -> list[Fields]:
    """Project checkout and declared dependencies without inferring code from titles."""
    links: list[Fields] = []
    reviews = {
        job["visit"]: job
        for job in state["jobs"].values()
        if job["status"] == "verified" and job.get("measurement")
    }
    for child, visit in state["visits"].items():
        if jid := visit.get("from_job"):
            links.append(
                {
                    "parent": state["jobs"][jid]["visit"],
                    "child": child,
                    "mode": "inherit",
                    "job": jid,
                    "candidate": visit["base"],
                }
            )
        if not visit.get("inputs"):
            continue
        review = reviews.get(child)
        contributions: Fields = {}
        if review and review.get("candidate") == visit.get("candidate"):
            contributions = json.loads(review["measurement"]).get("contributions", {})
        for item in json.loads(visit["inputs"]):
            link = {
                "parent": item["visit"],
                "child": child,
                "job": item["job"],
                "mode": item["mode"],
                "candidate": item["candidate"],
            }
            if review and item["mode"] != "reference" and item["job"] in contributions:
                link.update(
                    review_job=review["job"],
                    evidence=contributions[item["job"]],
                    result=review["candidate"],
                )
            links.append(link)
    return links
