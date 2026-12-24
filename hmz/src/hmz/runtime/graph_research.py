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
    origin: Literal["user", "operator", "B", "worker", "joint"] | None = None
    mechanism: Literal["new", "combination", "tuning", "measurement"] | None = None

    @model_validator(mode="after")
    def check_attribution(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit unknown attribution instead of null.")
        return self


class Build(BaseModel):
    """Paired binaries use the same device and inputs."""

    model_config = ConfigDict(extra="forbid", strict=True)
    revision: Text
    parent: Text
    binary: Text
    baseline_binary: Text
    device: Text
    input: Text


class Sample(BaseModel):
    """Two observations at one measurement boundary."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    scope: Literal["op", "graph"]
    shape: Text
    mask: Text
    mode: Literal["trace", "replay"]
    repeats: int = Field(gt=0)
    baseline_ms: float = Field(gt=0)
    candidate_ms: float = Field(gt=0)


class Assessment(BaseModel):
    """Independent claims, distinct from the daemon's verification verdict."""

    model_config = ConfigDict(extra="forbid", strict=True)
    precision: Literal["pass", "fail", "unknown"]
    speed: Literal["gain", "neutral", "regression", "untested"]
    promotion: Literal["recommend", "hold", "reject"]


class Evidence(BaseModel):
    """Optional details preserve reports from before paired measurements."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    skills: dict[Metric, Text] | None = Field(default=None, min_length=1, max_length=8)
    build: Build | None = None
    samples: list[Sample] | None = Field(default=None, min_length=1, max_length=32)
    assessment: Assessment | None = None

    def check_build(self, job: Fields) -> None:
        """Bind a reported build to the specific job, never the current branch."""
        if self.build and (
            self.build.parent != job.get("base")
            or self.build.revision != (job.get("candidate") or job.get("base"))
        ):
            raise ValueError("Build revision or parent differs from this job.")
        if self.assessment and self.assessment.speed != "untested":
            commands = json.loads(job.get("commands", "[]"))
            commands.append({"devices": job.get("devices", ""), "exit_code": 0})
            remotes = [
                (name, c["exit_code"])
                for c in commands
                for name in c["devices"].split(",")
                if ":remote:" in name
            ]
            if remotes and not any(
                name.startswith("exclusive:") and code == 0 for name, code in remotes
            ):
                raise ValueError("Remote speed claims need an exclusive lease.")

    @model_validator(mode="after")
    def validate_claims(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit unknown fields instead of null.")
        if self.samples and not self.build:
            raise ValueError("Paired samples require build information.")
        claim = self.assessment
        if not claim:
            return self
        replay = [s for s in self.samples or [] if s.mode == "replay"]
        if claim.speed != "untested" and not replay:
            raise ValueError("Speed claims require uninstrumented replay.")
        if claim.speed == "gain" and not any(
            s.candidate_ms < s.baseline_ms for s in replay
        ):
            raise ValueError("Reported gain requires a faster replay.")
        slower = any(s.candidate_ms > s.baseline_ms for s in replay)
        if claim.speed == "regression" and not slower:
            raise ValueError("Reported regression requires a slower replay.")
        if claim.promotion == "recommend" and (
            claim.precision != "pass" or claim.speed != "gain" or slower
        ):
            raise ValueError(
                "Recommendation requires accuracy and a gain without replay regressions."
            )
        return self


type JobID = Annotated[str, StringConstraints(pattern=r"^J[1-9][0-9]*$")]
type Filename = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,58}\.(md|txt|json)$")
]


class Measurement(Evidence):
    """A verification session's observations, never an automatic verdict."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    contributions: dict[JobID, Text] | None = Field(
        default=None, min_length=1, max_length=8
    )
    protocol: Text
    evidence: Text
    metrics: dict[Metric, int | float] = Field(min_length=1, max_length=32)


def measurement_fields(
    answer: str | Reply, job: Fields | None = None, visit: Fields | None = None
) -> Fields:
    """Validate a measurement separately from the commit-bound verdict."""
    kind, payload = record(answer)
    if not kind:
        return {}
    if kind != "MEASURE":
        raise ValueError("Expected a measurement.")
    measurement = Measurement.model_validate_json(payload)
    if job:
        measurement.check_build(job)
    if measurement.contributions:
        sources = {
            item["job"]
            for item in json.loads((visit or {}).get("inputs", "[]"))
            if item["mode"] in {"apply", "adapt"}
        }
        if not measurement.contributions.keys() <= sources:
            raise ValueError(
                "Cite only declared apply or adapt inputs as contributions."
            )
    return {"measurement": measurement.model_dump_json(exclude_none=True)}


class Report(Evidence):
    """Unverified claims and the evidence offered for them."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    artifacts: list[Filename] | None = Field(default=None, min_length=1, max_length=4)
    finding: Text
    evidence: Text
    metrics: dict[Metric, int | float] = Field(max_length=32)
    proposals: list[Proposal] = Field(max_length=4)
    outcome: Literal["success", "negative", "blocked", "partial"] | None = None
    reason: Text | None = None
    checkpoint: Text | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.artifacts and len(set(self.artifacts)) != len(self.artifacts):
            raise ValueError("Duplicate artifact names.")
        if (
            self.assessment
            and self.assessment.promotion == "recommend"
            and self.outcome in {"blocked", "partial", "negative"}
        ):
            raise ValueError("This outcome cannot recommend promotion.")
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


def report_fields(
    answer: str | Reply | Report, job: Fields, edges: dict[str, Fields]
) -> Fields:
    """Freeze IDs alongside the job result so replay never needs a second write."""
    if isinstance(answer, Report):
        report = answer
    else:
        kind, payload = record(answer)
        if not kind:
            return {}
        if kind != "RESULT":
            raise ValueError("Expected a research report.")
        report = Report.model_validate_json(payload)
    report.check_build(job)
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
                **proposal.model_dump(exclude_none=True),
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
