"""Bounded worker reports. A proposal is not permission to traverse."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from hmz.runtime.graph_reply import record

if TYPE_CHECKING:
    from hmz.runtime.graph import Fields
    from hmz.runtime.graph_reply import Reply

type Text = Annotated[
    str, StringConstraints(min_length=1, max_length=1024, pattern=r"\S")
]
type Metric = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
]


class Proposal(BaseModel):
    """One falsifiable direction, not an executable action."""

    model_config = ConfigDict(extra="forbid", strict=True)
    target: Text
    hypothesis: Text
    gain: Text
    falsification: Text
    cost: Text


class Measurement(BaseModel):
    """A verification session's observations, never an automatic verdict."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    protocol: Text
    evidence: Text
    metrics: dict[Metric, int | float] = Field(min_length=1, max_length=32)


def measurement_fields(answer: str | Reply) -> Fields:
    """Validate a measurement separately from the commit-bound verdict."""
    kind, payload = record(answer)
    if not kind:
        return {}
    if kind != "MEASURE":
        raise ValueError("Expected a measurement.")
    measurement = Measurement.model_validate_json(payload)
    return {"measurement": measurement.model_dump_json()}


class Report(BaseModel):
    """Unverified claims and the evidence offered for them."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    finding: Text
    evidence: Text
    metrics: dict[Metric, int | float] = Field(max_length=32)
    proposals: list[Proposal] = Field(max_length=4)
    outcome: Literal["success", "negative", "blocked", "partial"] | None = None
    reason: Text | None = None
    checkpoint: Text | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit unknown fields instead of null.")
        if not self.outcome and (self.reason or self.checkpoint):
            raise ValueError("Experiment details require outcome.")
        if self.outcome in {"blocked", "partial"} and not (
            self.reason and self.checkpoint
        ):
            raise ValueError(
                "Blocked or partial experiments need reason and checkpoint."
            )
        return self


def normalized(target: str) -> str:
    """Ignore case and whitespace variations when identifying duplicate paths."""
    return " ".join(target.casefold().split())


def report_fields(answer: str | Reply, job: Fields, edges: dict[str, Fields]) -> Fields:
    """Freeze IDs alongside the job result so replay never needs a second write."""
    kind, payload = record(answer)
    if not kind:
        return {}
    if kind != "RESULT":
        raise ValueError("Expected a research report.")
    report = Report.model_validate_json(payload)
    seen = {
        normalized(e["target"]) for e in edges.values() if e["source"] == job["visit"]
    }
    proposals: list[Fields] = []
    for proposal in report.proposals:
        key = normalized(proposal.target)
        if key in seen:
            continue
        seen.add(key)
        proposals.append(
            {
                **proposal.model_dump(),
                "source": job["visit"],
                "job": job["job"],
                "by": "worker",
                "edge": f"E{len(edges) + len(proposals) + 1}",
                "decision": "deferred",
                "reason": proposal.hypothesis,
                "proposal": "worker",
            }
        )
    return {
        "report": report.model_dump_json(exclude={"proposals"}, exclude_none=True),
        **report.model_dump(
            include={"outcome", "reason", "checkpoint"}, exclude_none=True
        ),
        "proposals": json.dumps(proposals, ensure_ascii=False),
    }
