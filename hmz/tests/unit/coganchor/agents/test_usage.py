"""Cumulative ACP counters are not per-request deltas."""

from unittest.mock import patch

from hmz.coganchor.agents.codex_rates import RateCard
from hmz.coganchor.agents.usage import CodexUsage, CopilotUsage


def test_counters_survive_commands_and_resets() -> None:
    adapter = CopilotUsage()
    state = adapter.update({}, {"inputTokens": 15110, "outputTokens": 5})
    counts = {"inputTokens": 30264, "outputTokens": 10}
    state = adapter.update(state, counts)
    assert adapter.update(state, counts)["counts"] == counts
    assert adapter.update(state, {})["counts"] == counts
    assert adapter.update(state, {"inputTokens": 7})["counts"] == {
        "inputTokens": 30271,
        "outputTokens": 10,
    }


def test_codex_never_prices_unknown_speed_model_or_legacy_tokens() -> None:
    adapter = CodexUsage()
    state = {"counts": {"totalTokens": 10, "inputTokens": 10, "outputTokens": 0}}
    card = RateCard(checked=1, fetched=1, rates={"gpt-6-sol": [50000, 5000, 250000]})
    delta = {"model": "gpt-6-sol", "tier": "default", "input": 10}
    with patch("hmz.coganchor.agents.codex_rates.current", return_value=card):
        state = adapter.update(state, {**delta, "tier": "fast"})
        state = adapter.update(state, {**delta, "model": "gpt-6-unknown"})
        assert adapter.estimate(state)["billing"] == "unavailable"
        state = adapter.update(state, delta)
    assert state["counts"]["totalTokens"] == 40
    assert adapter.estimate(state)["nano_credits"] == 500000
    assert adapter.estimate(state)["billing"] == "partial"
