"""Shared graph guidance and scheduling observations for A and B."""

from typing import Any

from hmz.model.agents import read_back

GRAPH_STREAM = "Graph console A. Stream reply text. "
DEFAULT_AGENT = "copilot-rsi/gpt-6.1-sol"

_MIN_WORKERS = 3
PARALLEL_GUIDANCE = (
    f"For open-ended exploration aim for {_MIN_WORKERS}-5 independent active workers when useful, "
    "not a quota. Follow human scope and concurrency preferences first. Respect "
    "decision, time and token budgets, dependencies, capacity, locks and leases. "
    "A queued job is not running; an idle device alone is not proof of capacity. "
    "An unvisited edge may already be covered by work on its source. Check evidence "
    "before suggesting work; never duplicate tasks or invent busywork."
)


def check_agent(agent: str, expected: str = "") -> None:
    """Compare concrete specs, treating omitted effort and :auto alike."""
    spec = read_back(agent)
    if spec is None or "/" not in agent:
        raise ValueError("Expected a concrete graph agent: CLI/MODEL[:EFFORT].")
    if expected and spec != read_back(expected):
        raise ValueError(f"Graph is bound to {expected}; cannot use {agent}.")


def origin(edges: dict[str, dict[str, str]], source: str) -> str:
    """Trace edge-on-edge proposals to their originating visit."""
    while source in edges:
        source = edges[source]["source"]
    return source


def _available_path(state: dict[str, Any], eid: str) -> bool:
    edges = state["edges"]
    source = eid
    while source in edges:
        edge = edges[source]
        if (source == eid or edge.get("proposal")) and edge["decision"] != "selected":
            return False
        if edge.get("proposal") and not (
            edge.get("by") == "human"
            or (state.get("policy") == "b-only" and edge.get("by") == "B")
        ):
            return False
        source = edge.get("source", "")
    visit = state["visits"].get(source)
    return bool(visit and not visit.get("held") and visit.get("storage") != "archived")


def parallel_context(state: dict[str, Any]) -> dict[str, Any]:
    """Surface possible independent work across the full graph, not just recent events."""
    running = {
        jid: job["visit"]
        for jid, job in state["jobs"].items()
        if job["status"] == "running"
    }
    queued = {
        tid: item for tid, item in state["queue"].items() if item["status"] == "queued"
    }
    occupied = set(running.values()) | {item["visit"] for item in queued.values()}
    visits = state["visits"]
    used = {v.get("via") for v in visits.values()}
    candidates = {
        vid: v["status"]
        for vid, v in visits.items()
        if vid not in occupied
        and not v.get("held")
        and v.get("storage") != "archived"
        and v["status"] in {"ready", "open"}
    }
    paths = [
        eid for eid in state["edges"] if eid not in used and _available_path(state, eid)
    ]
    run = state["run"]
    waiting = {
        tid: item["waiting_for"]
        for tid, item in queued.items()
        if item.get("waiting_for")
    }
    for jid in running:
        leases = state["jobs"][jid].get("device_leases", [])
        if leases and all(lease["state"] == "waiting" for lease in leases):
            waiting[jid] = "; ".join(
                lease.get("waiting_for") or lease["devices"] for lease in leases
            )
    review = "check dependencies and capacity"
    if state["paused"] or run.get("status") != "running":
        review = "not scheduling"
    elif len(running) + len(queued) - len(waiting) < _MIN_WORKERS:
        review = (
            "check independent candidates before waiting"
            if candidates or paths or state.get("undecided")
            else "consider a distinct hypothesis or independent verification before waiting"
        )
    return {
        "review": review,
        "running": running,
        "queued": {tid: item["visit"] for tid, item in queued.items()},
        "waiting_for": waiting,
        "idle_candidates": candidates,
        "selected_without_visit": paths,
    }


EXPERIMENT_APPROVAL = (
    "Default to approval for experiments within the authorized scope. "
    "Daemon device-locks are the sole internal device coordination mechanism. "
    "Honor explicit, traceable, applicable external restrictions; otherwise "
    "require no additional approval, receipt or proof of non-interference."
)
