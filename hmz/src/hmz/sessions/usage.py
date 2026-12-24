"""Provider-specific usage semantics behind a common session snapshot."""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

from hmz import atomic, places

if TYPE_CHECKING:
    from pathlib import Path

type Snapshot = dict[str, Any]


class UsageAdapter:
    """Normalize provider counters; unknown providers use the caller's estimates."""

    name = ""

    def path(self, ident: str) -> Path:
        """Keep provider identifiers out of filenames."""
        key = hashlib.sha256(f"{self.name}:{ident}".encode()).hexdigest()
        return places.state() / "usage" / f"{key}.json"

    def read(self, ident: str) -> Snapshot:
        """Load the latest snapshot, if one has been reported."""
        try:
            return json.loads(self.path(ident).read_bytes())
        except FileNotFoundError:
            return {}

    def update(self, previous: Snapshot, usage: Snapshot) -> Snapshot:
        """Combine one provider response with its previous snapshot."""
        raise NotImplementedError

    def record(
        self, ident: str, usage: Snapshot, context: dict[str, int], *, compact: bool
    ) -> None:
        """Persist normalized data without retaining prompts or model replies."""
        path = self.path(ident)
        path.parent.mkdir(parents=True, exist_ok=True)
        previous = self.read(ident)
        current = self.update(previous, usage)
        current.update(
            provider=self.name,
            compact=compact,
            context=context or previous.get("context", {}),
        )
        atomic.writes(path, json.dumps(current), mode=0o600)


class CopilotUsage(UsageAdapter):
    """Copilot ACP returns session totals, including for informational commands."""

    name = "Copilot"

    def update(self, previous: Snapshot, usage: Snapshot) -> Snapshot:
        counts = dict(previous.get("counts", {}))
        last = dict(previous.get("last", {}))
        for key in (
            "inputTokens",
            "outputTokens",
            "totalTokens",
            "thoughtTokens",
            "cachedReadTokens",
            "cachedWriteTokens",
        ):
            value = usage.get(key)
            if type(value) is int and value >= 0:
                before = last.get(key, 0)
                counts[key] = counts.get(key, 0) + (
                    value - before if value >= before else value
                )
                last[key] = value
        return {"counts": counts, "last": last}


class CodexUsage(UsageAdapter):
    """The Codex session meter receives deltas with cache reads split out."""

    name = "Codex"

    def update(self, previous: Snapshot, usage: Snapshot) -> Snapshot:
        counts = dict(previous.get("counts", {}))
        cached = int(usage.get("cache_read", 0))
        inputs = int(usage.get("input", 0)) + cached
        outputs = int(usage.get("output", 0))
        last = {
            "inputTokens": inputs,
            "cachedReadTokens": cached,
            "outputTokens": outputs,
            "totalTokens": inputs + outputs,
        }
        for key, value in last.items():
            counts[key] = counts.get(key, 0) + value
        estimates = list(previous.get("estimates", []))
        model = usage.get("model", "")
        if usage.get("tier") == "default" and re.fullmatch(
            r"gpt-[0-9][a-z0-9.-]*", model
        ):
            from .codex_rates import current

            card = current()
            if card.fetched and (rates := card.rates.get(model)):
                tokens = [inputs - cached, cached, outputs]
                version = {
                    "model": model,
                    "speed": "standard",
                    "fetched": card.fetched,
                    "rates": rates,
                    "stale": card.stale,
                }
                if estimates and all(estimates[-1][k] == v for k, v in version.items()):
                    prior = estimates.pop()
                    tokens = [
                        a + b for a, b in zip(tokens, prior["tokens"], strict=True)
                    ]
                cost = sum(a * b for a, b in zip(tokens, rates, strict=True))
                estimates.append({**version, "tokens": tokens, "nano_credits": cost})
        return {"counts": counts, "last": last, "estimates": estimates}

    @staticmethod
    def estimate(row: Snapshot) -> Snapshot:
        estimates = row.get("estimates", [])
        if not estimates:
            return {"billing": "unavailable", "currency": "Credits"}
        priced = sum(sum(item["tokens"]) for item in estimates)
        return {
            "currency": "Credits",
            "nano_credits": sum(item["nano_credits"] for item in estimates),
            "billing": "complete"
            if priced == row["counts"]["totalTokens"]
            else "partial",
            "stale": any(item["stale"] for item in estimates),
        }


ADAPTERS: dict[str, UsageAdapter] = {"Copilot": CopilotUsage(), "Codex": CodexUsage()}
