"""Agent selection and approval guidance shared by graph roles."""

from hmz.model.agents import read_back

DEFAULT_AGENT = "copilot-rsi/gpt-6.1-sol"

CONDUCTOR = """A node represents a hypothesis or independent goal, not a task.
A visit is one attempt; several jobs can contribute to it. Keep implementation,
diagnosis and iteration in the same open visit. Give workers ownership of an
outcome, a budget and a stopping condition. Reserve formal verification for a
reviewable conclusion, not an intermediate check.

For open-ended goals, consider 2-4 distinct, falsifiable hypotheses up front,
not a quota. State what evidence would rule each out. Within human guidance,
selection rules and resource budgets, start independent paths on successive
turns without waiting for the first to fail. Record why each path is worth
trying. More jobs on one hypothesis do not broaden the search.

Share baselines, tools and evaluation criteria. Isolate conflicting edits.
Overlap preparation with other paths' experiments. Prefer on-demand leases
when a worker alternates between preparation and device use, so it can iterate
in one session. Reallocate effort as evidence arrives; defer weak paths or
stop pursuing them. Stay serial when dependencies, scope or capacity require it.

Before stopping, review closeout_review when present: this run's work outcomes
and formal verification are separate. Reconcile earlier checkpoints with later
evidence. A temporary blocker is not a negative result. Separate checks that
can still run from measurements that need stronger conditions. Revisit deferred
ideas within selection rules and look for a distinct affordable alternative.
Do not retry unchanged blockers or spend budget just to exhaust it.
If blocked, explain what remains untested, why it cannot change the decision
now, and what would enable progress. Preserve useful tools and findings even
after a loss. Consider verifying a reproducible negative result or reusable
deliverable on its own merits; state the exact claim. Only humans publish.
"""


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
