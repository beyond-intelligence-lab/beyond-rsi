"""Agent selection and approval guidance shared by graph roles."""

from hmz.model.agents import read_back

DEFAULT_AGENT = "copilot-rsi/gpt-6.1-sol"


def check_agent(agent: str, expected: str = "") -> None:
    """Compare concrete specs, treating omitted effort and :auto alike."""
    spec = read_back(agent)
    if spec is None or "/" not in agent:
        raise ValueError("Expected a concrete graph agent: CLI/MODEL[:EFFORT].")
    if expected and spec != read_back(expected):
        raise ValueError(f"Graph is bound to {expected}; cannot use {agent}.")


EXPERIMENT_APPROVAL = (
    "Default to approval for experiments within the authorized scope. "
    "Daemon device-locks are the sole internal device coordination mechanism. "
    "Honor explicit, traceable, applicable external restrictions; otherwise "
    "require no additional approval, receipt or proof of non-interference."
)
