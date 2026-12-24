"""Read-only renderers over a graph revision."""

from __future__ import annotations

import json
import textwrap
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable

type Row = dict[str, Any]

_ACTIONS = {
    "explore": ("Start exploration with B", "让 B 开始探索"),
    "stop": ("Stop B and cancel queued work", "停止 B 并取消未启动的任务"),
    "steer": ("Guide B", "向 B 发送指导"),
    "edge": ("Add a path", "添加研究路径"),
    "decide": ("Review a path", "决定研究路径"),
    "pause": ("Pause new work", "暂停派发新任务"),
    "resume": ("Resume scheduling", "恢复任务调度"),
    "answer": ("Answer a question", "答复问题"),
    "resolve": ("Ask B to resolve a question", "交给 B 处理问题"),
    "publish": ("Publish verified commit locally", "将已验证提交发布到本地共享分支"),
    "archive": ("Archive and remove worktree", "归档并移除工作树"),
    "restore": ("Restore worktree", "恢复工作树"),
    "reconcile": ("Recorded correction", "已追加恢复记录"),
}
_FIELDS = {
    "message": ("Message", "内容"),
    "steps": ("Max planning steps", "规划步数上限"),
    "continuous": ("Unlimited decisions", "不限规划步数"),
    "max_seconds": ("Time limit (seconds)", "时间上限 (秒)"),
    "max_tokens": ("Token limit", "Token 上限"),
    "visit": ("Visit", "节点访问"),
    "source": ("From", "起点"),
    "target": ("To", "终点"),
    "edge": ("Path", "路径"),
    "decision": ("Decision", "决定"),
    "reason": ("Reason", "理由"),
    "question": ("Question", "问题"),
    "reply": ("Reply", "答复"),
}


def proposal(actions: list[Row], agent: str, *, chinese: bool) -> str:
    """Render the exact ordered actions awaiting confirmation, not model prose."""
    lang = int(chinese)
    lines = ["", ("Pending approval · not executed", "等待确认 · 尚未执行")[lang]]
    for index, item in enumerate(actions, 1):
        op, params = item["op"], item["params"]
        lines.append(f"  {index}. {_ACTIONS[op][lang]}")
        if op == "explore":
            lines.append(f"     B · {agent}")
        if op in {"pause", "resume"} and "visit" not in params:
            lines.append(("     Scope: entire graph", "     范围: 整张研究图")[lang])
        for key, labels in _FIELDS.items():
            if key in params:
                value = str(params[key]).replace("\n", "\n       ")
                label = (
                    ("Goal", "研究目标")[lang]
                    if op == "explore" and key == "message"
                    else labels[lang]
                )
                lines.append(f"     {label}: {value}")
    lines.extend(
        [
            "",
            (
                "Confirm: y/yes to execute · n/no to cancel",
                "输入 y/yes/是/确认 执行  ·  n/no/否/取消 取消",
            )[lang],
        ]
    )
    return "\n".join(lines)


def receipt(op: str, result: Row, *, chinese: bool, paused: bool = False) -> str:
    """Only describe the operation acknowledged by the daemon."""
    lang = int(chinese)
    if paused and op in {"explore", "steer", "decide", "answer", "resume"}:
        key = result.get("run") or result.get("edge") or result.get("question") or ""
        return (
            f"{op} {key} recorded. Graph still paused. Ask A to resume the whole graph.",
            f"已记录 {op} {key}。全图仍暂停。请告诉 A 解除全图暂停。",
        )[lang]
    if op == "explore":
        return (
            f"B started exploration {result['run']}. Follow progress with /graph.",
            f"B 已启动探索 {result['run']}。输入 /graph 查看进度。",
        )[lang]
    if op == "stop":
        return (
            f"Stopping {result['run']}. Started jobs will finish.",
            f"正在停止 {result['run']}。已启动的任务会继续收尾。",
        )[lang]
    if op == "resolve" and result.get("route"):
        return (f"Still waiting for {result['route']}", f"仍需 {result['route']} 答复")[
            lang
        ] + f" · {result['question']}"
    title = ("Done", "已执行")[lang]
    facts = [
        str(result[k])
        for k in (
            "run",
            "job",
            "change",
            "visit",
            "edge",
            "question",
            "decision",
            "reply",
            "commit",
            "digest",
        )
        if result.get(k)
    ]
    if "bytes" in result:
        facts.append(f"{result['bytes']} bytes")
    return " · ".join([title, _ACTIONS[op][lang], *facts])


def _values(values: Row) -> str:
    return "  ·  ".join(f"{k}: {v}" for k, v in values.items()) or "—"


def credit_unit(agent: str) -> str:
    """Keep OpenAI estimates distinct from GitHub's billed AIC."""
    return "Credits" if agent.partition("/")[0].partition("@")[0] == "codex" else "AIC"


def credit_label(row: Row) -> str:
    """Format reported credits without converting absent billing into zero."""
    estimated = row.get("currency") == "Credits"
    key, unit = ("nano_credits", "Credits") if estimated else ("nano_aiu", "AIC")
    if key not in row:
        return f"{unit} unavailable"
    amount = row[key] / 1_000_000_000
    value = f"{amount:,.2f}"
    if amount and value == "0.00":
        value = "<0.01"
    partial = row.get("partial") or row.get("billing") == "partial"
    return (
        ("~" if estimated else "")
        + f"{value} {unit}"
        + (" (partial)" if partial else "")
        + (" (stale rates)" if row.get("stale") else "")
    )


def _subtotal(row: Row) -> str:
    total = row.get("totalTokens")
    if total is None and "inputTokens" in row and "outputTokens" in row:
        total = row["inputTokens"] + row["outputTokens"]
    tokens = f"{total:,} tokens" if total is not None else "tokens unavailable"
    if total is not None and row.get("tokens_partial"):
        tokens += " (partial)"
    cache = ""
    if row.get("inputTokens") and "cachedReadTokens" in row:
        cache = f" · {row['cachedReadTokens'] / row['inputTokens']:.1%} cached input"
    return f"{credit_label(row)} · {tokens}{cache}"


def usage(data: Row) -> str:
    """Keep estimates and context occupancy separate from billed totals."""
    summary = "Graph total · " + _subtotal(data["total"])
    lines = [summary, "Native: " + _values(data["native"])]
    if pricing := data.get("pricing"):
        status = "unavailable"
        if pricing["fetched"]:
            stamp = datetime.fromtimestamp(pricing["fetched"], UTC)
            status = (
                "stale cache" if pricing["stale"] else "cached"
            ) + f" · {stamp:%Y-%m-%d %H:%M UTC}"
        lines.append(f"Pricing · OpenAI Standard · {status} · estimates, not charges")
        if rates := pricing.get("rates"):
            prices = " / ".join(f"{rate / 1000:g}" for rate in rates)
            lines.append(
                f"  {pricing['model']} · {prices} Credits per 1M tokens"
                " (input / cached input / output)"
            )
    for key, session in data["sessions"].items():
        lines.append(
            f"  {session['role']} · {key} · {credit_label(session)} · "
            + _values(session["counts"])
        )
        if session["context"]:
            lines.append("    Context: " + _values(session["context"]))
    if data["unavailable"]:
        lines.append("  Unavailable: " + ", ".join(data["unavailable"]))
    if data["estimated"]:
        lines.append("  Estimated: " + _values(data["estimated"]))
    lines.append(
        _values({k: v for k, v in data.items() if not isinstance(v, (list, dict))})
    )
    for group in ("visits", "runs", "roles"):
        if rows := data[group]:
            lines.append(group.title())
            lines.extend(f"  {key} · {_subtotal(row)}" for key, row in rows.items())
    if "limit" in (budget := data["budget"]):
        lines.append(f"{budget['run']} budget · {budget_label(budget)}")
    lines.append(summary)
    return "\n".join(lines)


HELP = """\
Enter           Send the whole draft; Ctrl+J inserts a newline
Left / Right    Move the cursor through the draft, including across lines
Backspace / Del Delete the character to the left / right of the cursor
Paste           Keep multiple lines in the draft on bracketed-paste terminals
/graph          Show visits and exploration paths
/research       Inspect reported evidence, proposals and patch usage
/reconcile      List missed results; /reconcile JOB previews a correction
/pending        List decisions, paused branches and unfinished work
/compare V1 V2  Compare recorded jobs and candidate commits
/usage          Show graph credits, tokens, cached input and budget by role, visit and run
/compact        Compact the foreground conversation
/quit           Leave the console without stopping B
/help           Show these commands"""


def correction(item: Row, *, details: bool = False) -> str:
    """Describe what would change without treating agent text as instructions."""
    prefix = f"{item['job']} · {item['visit']} · event {item['source']}"
    change = item["change"]
    if change == "inspect":
        return f"{prefix} · inspect only: {item['reason']}"
    if change == "report":
        proposals = json.loads(item["proposals"])
        summary = f"restore report and {len(proposals)} deferred proposals"
    elif change == "verify":
        summary = f"rejected -> verified for {item['candidate']} (no publication)"
    else:
        summary = f"restore measurement for {item['candidate']}"
    lines = [f"{prefix} · {summary}"]
    if details:
        if "report" not in item and "measurement" not in item:
            return lines[0]
        report = json.loads(item.get("report") or item["measurement"])
        if "report" in item:
            lines.append(f"  Finding: {report['finding']}")
            for edge in json.loads(item["proposals"]):
                lines.extend(
                    [
                        f"  {edge['edge']} [deferred] {edge['target']}: {edge['hypothesis']}",
                        f"    Gain: {edge['gain']} · Cost: {edge['cost']}",
                        f"    Falsification: {edge['falsification']}",
                    ]
                )
        else:
            lines.append(f"  Protocol: {report['protocol']}")
        lines.append(f"  Evidence: {report['evidence']}")
        lines.append("  Metrics: " + _values(report["metrics"]))
    return "\n".join(lines)


def run_label(run: Row) -> str:
    """Show whether a live conductor last chose to wait or needs correction."""
    mode = run.get("status", "idle")
    if mode == "running":
        last = run.get("last", {}).get("op")
        if last == "wait":
            return "waiting for changes"
        if last == "invalid":
            return "invalid plan"
    return mode


def budget_label(run: Row) -> str:
    """Use the same budget counters in plain and rich graph views."""
    parts = [f"{run['steps']}/{run['limit']} steps"]
    if "elapsed_seconds" in run:
        elapsed = str(run["elapsed_seconds"])
        if "max_seconds" in run:
            elapsed += f"/{run['max_seconds']}"
        parts.append(f"{elapsed}s")
    if "max_tokens" in run:
        parts.append(f"{run['tokens']}/{run['max_tokens']} tokens")
    if run.get("reason"):
        parts.append(run["reason"])
    if "finalization_calls" in run:
        parts.append(f"Finalization: {run['finalization_calls']} calls")
    return " · ".join(parts)


def lease_lines(state: Row) -> list[str]:
    """Use live allocations, never infer command ownership from a running job."""
    lines: list[str] = []
    for jid, job in state["jobs"].items():
        if job["status"] != "running":
            continue
        prefix = f"{jid} · {job.get('visit', '-')}"
        if "device_leases" not in job and job.get("devices") == "on-demand":
            lines.append(f"{prefix} · lease unknown (older daemon)")
        if revision := job.get("guidance_revision"):
            polled = revision == job.get("guidance_read")
            lines.append(
                f"{prefix} · guidance {revision} · {'polled' if polled else 'pending poll'}"
            )
        leases = job.get("device_leases", [])
        if len(leases) > 1:
            held = sum(lease["state"] == "held" for lease in leases)
            own = sum("(same job)" in lease.get("waiting_for", "") for lease in leases)
            lines.append(
                f"{prefix} · {held} held · {len(leases) - held} waiting · {own} blocked by same job"
            )
        for lease in leases:
            minutes, seconds = divmod(lease["elapsed_seconds"], 60)
            duration = f"{minutes}m{seconds:02}s" if minutes else f"{seconds}s"
            line = f"{prefix} · {lease['state']} {duration} · {lease['devices']}"
            if reason := lease.get("waiting_for"):
                line += f" · {reason.removeprefix(lease['devices'].partition(':')[2] + ' ')}"
            lines.append(line)
    return lines


def code_links(state: Row) -> dict[str, list[str]]:
    """Index explicit code ancestry in both directions, separately from proposal traversal."""
    from hmz.runtime.graph import origin

    links: dict[str, list[str]] = {}
    for child, visit in state["visits"].items():
        job = visit.get("from_job")
        if not job:
            continue
        parent = state["jobs"][job]["visit"]
        proposal = origin(state["edges"], visit.get("via", ""))
        links.setdefault(parent, []).append(f"Code to {child} via {job}")
        if proposal and proposal != parent:
            links.setdefault(child, []).append(
                f"Proposal from {proposal}, code from {parent}/{job}"
            )
    for edge in state.get("lineage", []):
        if edge["mode"] == "inherit":
            continue
        parent, child, job = edge["parent"], edge["child"], edge["job"]
        status = "context only" if edge["mode"] == "reference" else "declared"
        if edge.get("review_job"):
            status = f"reviewed by {edge['review_job']}"
        label = f"{edge['mode']} {job} @ {edge['candidate'][:12]} [{status}]"
        links.setdefault(parent, []).append(f"To {child} · {label}")
        links.setdefault(child, []).append(f"From {parent} · {label}")
    return links


def _graph(state: Row) -> str:
    run = state["run"]
    mode = "paused" if state["paused"] else run_label(run)
    lines = [f"Graph r{state['revision']} | {mode}"]
    if "limit" in run:
        lines.append(budget_label(run))
    deferred = sum(e.get("decision") == "deferred" for e in state["edges"].values())
    queued = {
        k: q for k, q in state.get("queue", {}).items() if q["status"] == "queued"
    }
    if deferred or queued:
        active = sum(j["status"] == "running" for j in state["jobs"].values())
        lines.append(
            f"Deferred paths {deferred} | Queued assignments {len(queued)} | Running jobs {active}"
        )
        for key, item in queued.items():
            lines.append(
                f"  {key} {item['visit']} · {item.get('waiting_for') or 'pending admission'}"
            )
    lines.extend(lease_lines(state))
    if run.get("error"):
        lines.append(f"B: {run['error']}")
    lines.extend(
        f"{field}: {run[field]}"
        for field in ("summary", "checkpoint", "finalization_error")
        if run.get(field)
    )
    children: dict[str, list[str]] = {}
    labels: dict[str, str] = {}
    links = code_links(state)
    for key, visit in state["visits"].items():
        children.setdefault(visit.get("via") or "", []).append(key)
        label = f"{key} {visit['node']} [{visit['status']}]"
        if visit.get("storage") == "archived":
            label += " (archived)"
        if visit.get("held"):
            label += f" paused by {visit['held']}"
        if visit.get("after"):
            label += f" after {visit['after']}"
        if visit.get("from_job"):
            label += f" | code from {_lineage(state, visit)}"
        labels[key] = " | ".join([label, *links.get(key, [])])
    for key, edge in state["edges"].items():
        children.setdefault(edge["source"], []).append(key)
        labels[key] = f"{key} -> {edge['target']} [{edge['decision']}] {edge['reason']}"
        if edge.get("origin"):
            labels[key] += f" | origin {edge['origin']}"
    stack = [(key, "") for key in reversed(children.get("", []))]
    while stack:
        key, indent = stack.pop()
        lines.append(indent + labels[key])
        stack.extend(
            (child, indent + "  ") for child in reversed(children.get(key, []))
        )
    if not labels:
        lines.append("No visits yet.")
    return "\n".join(lines)


def proposals(state: Row, *, human_only: bool = True) -> dict[str, Row]:
    """Keep deferred paths visible to A even when B owns their review."""
    if human_only and state.get("policy") == "b-only":
        return {}
    return {
        key: edge
        for key, edge in state["edges"].items()
        if edge.get("proposal") and edge["decision"] == "deferred"
    }


class Notice(NamedTuple):
    """One pending item, with a severity independent of its owner."""

    level: Literal["STATUS", "WARNING", "ERROR"]
    message: str


def blockers(state: Row) -> dict[str, Notice]:
    """Current waits, independent of whether their original notices were read."""
    result: dict[str, Notice] = {}
    run = state.get("run", {})
    if state["paused"]:
        result["Graph"] = Notice(
            "WARNING",
            "Graph paused. Ask A to resume the whole graph. "
            "Selecting a path or starting an exploration does not lift the pause.",
        )
    for key, question in state.get("questions", {}).items():
        route = question["route"]
        if route == "closed":
            continue
        if route == "user":
            action = f"Your answer needed. Tell A how to answer {key}."
        elif question.get("policy") == "b-only":
            action = (
                f"Autonomous decision pending. Ask A to resolve {key}; no human answer needed."
                if "decision_chat" in question
                else "B is deciding autonomously. No human answer needed."
            )
        elif "decision_chat" in question:
            action = (
                f"B could not decide. Ask A to retry B's decision on {key} (resolve)."
            )
        else:
            action = f"Waiting for B. If unresolved, ask A to retry {key} (resolve)."
        message = f"{question['visit']} · {action}\n{question['text']}"
        if question.get("error"):
            message += f"\nB: {question['error']}"
        if route == "user":
            result[key] = Notice("WARNING", f"需要你回答 · {message}")
        elif question.get("error") or "decision_chat" in question:
            result[key] = Notice("WARNING", f"B 决策受阻 · {message}")
        else:
            result[key] = Notice("STATUS", f"B 正在处理 · 无需操作 · {message}")
    for key, visit in state.get("visits", {}).items():
        if visit.get("held") == key:
            result[key] = Notice(
                "WARNING", f"Branch paused. Ask A to resume {key} and its descendants."
            )
    queue = state.get("queue", {})
    latest_task = {item["visit"]: key for key, item in queue.items()}
    for key, item in queue.items():
        if item["status"] == "failed" and latest_task[item["visit"]] == key:
            job = state.get("jobs", {}).get(item.get("job"))
            failure = (
                "启动失败 · 未记录会话 · 不代表实验失败"
                if job and not job.get("chat")
                else "任务失败"
            )
            result[key] = Notice(
                "ERROR",
                f"{item['visit']} {failure} · {item.get('summary') or 'See /graph.'}",
            )
        if item["status"] == "interrupted":
            result[key] = Notice(
                "ERROR", f"{item['visit']} interrupted. Inspect before retrying."
            )
        elif item["status"] == "queued":
            visit = state["visits"][item["visit"]]
            if not (
                state["paused"] or visit.get("held") or visit["status"] == "waiting"
            ):
                reason = (
                    item.get("waiting_for")
                    or "Check concurrent jobs and resource availability."
                )
                result[key] = Notice(
                    "STATUS",
                    f"系统排队中 · 无需操作 · {item['visit']} queued. {reason}",
                )
    latest = {j["visit"]: k for k, j in state.get("jobs", {}).items()}
    for visit, key in latest.items():
        job = state["jobs"][key]
        if job.get("outcome") in {"blocked", "partial"}:
            result[key] = Notice(
                "WARNING",
                f"实验受阻 · {visit} {job['outcome']}: {job['reason']} "
                f"(checkpoint: {job['checkpoint']})",
            )
    status = run.get("status")
    if status == "finalizing":
        result[run["run"]] = Notice(
            "STATUS",
            f"{run['reason']} B is reviewing results. No new jobs will be issued.",
        )
    elif status == "draining":
        result[run["run"]] = Notice(
            "ERROR" if run["target"] == "failed" else "STATUS",
            f"Planning stopped: {run['reason']} Waiting for outstanding tasks "
            f"before ending as {run['target']}. Check /pending.",
        )
    elif status in {"failed", "interrupted", "limit"}:
        message = f"Exploration stopped ({status}). Inspect /graph before starting another run."
        if detail := run.get("error") or run.get("reason"):
            message += f"\n{detail}"
        if run.get("finalization_error"):
            message += f"\n{run['finalization_error']}"
        result[run["run"]] = Notice(
            "WARNING" if status == "limit" else "ERROR", message
        )
    elif status == "running" and not state["paused"]:
        if run["limit"] != "continuous" and run["steps"] >= int(run["limit"]):
            result[run["run"]] = Notice(
                "WARNING",
                "Planning budget exhausted. Waiting for outstanding tasks to finish.",
            )
        elif (
            run.get("last", {}).get("op") == "wait"
            and not result
            and not proposals(state)
            and not any(j["status"] == "running" for j in state["jobs"].values())
        ):
            result[run["run"]] = Notice(
                "WARNING",
                "B requested a wait. No active jobs. Tell A how to guide B to continue.",
            )
    return result


def _pending(state: Row) -> str:
    lines: list[str] = []
    waits = blockers(state)
    if state["paused"]:
        lines.append(f"[WARNING] {waits['Graph'].message}")
    for eid, edge in proposals(state).items():
        lines.append(
            f"[WARNING] user | {eid} {edge['source']} -> {edge['target']}: {edge['reason']}"
        )
    for owner in ("user", "B"):
        for key, q in state["questions"].items():
            if q["route"] == owner:
                lines.append(
                    f"[{waits[key].level}] {owner} | {key} {waits[key].message}"
                )
    for key, v in state["visits"].items():
        if v.get("held"):
            lines.append(f"[WARNING] {key} paused by {v['held']}")
            if key in waits:
                lines.append(f"  {waits[key].message}")
    for key, item in state["queue"].items():
        if item["status"] == "failed" and key in waits:
            lines.append(f"[ERROR] {key} {waits[key].message}")
        if item["status"] in {"queued", "interrupted"}:
            lease = f" [{item['devices']}]" if "devices" in item else ""
            level = waits[key].level if key in waits else "WARNING"
            lines.append(
                f"[{level}] {key} {item['visit']} {item['status']}{lease}: {item['task']}"
            )
            if key in waits:
                lines.append(f"  {waits[key].message}")
    run = state["run"].get("run")
    if run in waits:
        lines.append(f"[{waits[run].level}] {run} {waits[run].message}")
    for key, job in state["jobs"].items():
        if key in waits:
            lines.append(f"[{waits[key].level}] {key} {waits[key].message}")
        if job["status"] == "running":
            lease = f" [{job['devices']}]" if "devices" in job else ""
            lines.append(
                f"[STATUS] {key} {job['visit']} running{lease}: {job['agent']}"
            )
    return "\n".join(lines) or "Nothing pending."


def _lineage(state: Row, visit: Row) -> str:
    source = visit.get("from_job")
    base = visit.get("base", "unknown")[:12]
    if not source:
        return f"shared @ {base}"
    job = state["jobs"][source]
    shared = visit.get("shared", "unknown")[:12]
    return f"{job['visit']}/{source} [{job['status']}] @ {base} | shared @ {shared}"


def _conditions(report: Row) -> list[tuple[str, str, str, str, int]]:
    return sorted(
        (s["scope"], s["shape"], s["mask"], s["mode"], s["repeats"])
        for s in report.get("samples", [])
    )


def _comparison(state: Row, left: str, right: str) -> str:
    records: list[Row] = []
    for key in (left, right):
        visit = state["visits"][key]
        job = next(
            (
                j
                for j in state["jobs"].values()
                if j["visit"] == key
                and j["status"] == "verified"
                and j.get("candidate")
                and j["candidate"] == visit.get("candidate")
            ),
            None,
        )
        if not job or not job.get("measurement"):
            return f"Not comparable: {key} lacks a current verified measurement."
        if not job.get("fingerprint"):
            return f"Not comparable: {key} environment unknown."
        allocation = job.get("devices")
        if allocation == "on-demand":
            grants = {
                command["devices"] for command in json.loads(job.get("commands", "[]"))
            }
            # Staging and timing may legitimately use different modes on one phone.
            for grant in grants.copy():
                if (
                    grant.startswith("shared:remote:")
                    and "," not in grant
                    and (grant.replace("shared:", "exclusive:", 1) in grants)
                ):
                    grants.remove(grant)
            if len(grants) != 1:
                return f"Not comparable: {key} has no unique device allocation."
            allocation = grants.pop()
        records.append(
            {
                **json.loads(job["measurement"]),
                "environment": job["fingerprint"],
                "devices": allocation,
            }
        )
    a, b = records
    for field in ("environment", "protocol", "devices"):
        if a[field] != b[field]:
            return f"Not comparable: {field} mismatch."
    for key in ("device", "input", "parent", "baseline_binary"):
        if a.get("build", {}).get(key) != b.get("build", {}).get(key):
            return f"Not comparable: build {key} mismatch."
    if _conditions(a) != _conditions(b):
        return "Not comparable: sample conditions mismatch."
    common = sorted(a["metrics"].keys() & b["metrics"].keys())
    if not common:
        return "Not comparable: no common metrics."
    return "\n".join(
        [
            f"Verification reports | {left} -> {right}",
            *(
                f"  {name}: {a['metrics'][name]} -> {b['metrics'][name]}"
                for name in common
            ),
        ]
    )


def _details(report: Row) -> list[str]:
    lines = [
        f"    {key.title()}: {json.dumps(report[key], ensure_ascii=False)}"
        for key in ("assessment", "build", "skills", "contributions")
        if report.get(key)
    ]
    lines.extend(
        f"    {row['scope']} {row['shape']} mask={row['mask']} {row['mode']} "
        f"n={row['repeats']} · {row['baseline_ms']} -> {row['candidate_ms']} ms"
        for row in report.get("samples", [])
    )
    return lines


def _research(state: Row) -> str:
    usage = state["patches"]
    lines = [
        (
            f"Research r{state['revision']} | {usage['count']} patches | "
            f"{usage['bytes']} bytes / 64 MiB | {usage['limit'] - usage['bytes']} bytes free"
        )
    ]
    links = code_links(state)
    for vid, v in state["visits"].items():
        lines.append(
            f"{vid} {v['node']} via {v.get('via') or 'root'} | "
            f"{v['status']} | {v.get('storage', 'live')}"
        )
        lines.append(f"  Code: {_lineage(state, v)}")
        lines.extend(f"  {link}" for link in links.get(vid, []))
        if v["status"] in {"verified", "published"}:
            lines.append(
                f"  Review passed | published: {'yes' if v['status'] == 'published' else 'no'}"
                " | speedup requires measurement evidence"
            )
        reported = False
        for jid, j in state["jobs"].items():
            if j["visit"] != vid:
                continue
            if j.get("measurement"):
                reported = True
                data = json.loads(j["measurement"])
                lines.extend(
                    [
                        f"  {jid} verification report [{j['status']}] @ {j['candidate'][:12]}",
                        f"    Protocol: {data['protocol']}",
                        f"    Environment: {j.get('fingerprint') or 'unknown'}",
                        f"    Evidence: {data['evidence']}",
                        "    Metrics: " + _values(data["metrics"]),
                    ]
                )
                lines.extend(_details(data))
            if not j.get("report"):
                continue
            report = json.loads(j["report"])
            reported = True
            lines.append(f"  {jid} experiment: {report.get('outcome', 'unknown')}")
            lines.append(f"  {jid} self-reported: {report['finding']}")
            lines.extend(_details(report))
            if j.get("attachments"):
                lines.append(
                    "    Artifacts: " + ", ".join(json.loads(j["attachments"]))
                )
            lines.append(f"    Evidence: {report['evidence']}")
            lines.append(
                "    Metrics: "
                + (_values(report["metrics"]) if report["metrics"] else "unknown")
            )
        if not reported:
            lines.append("  No structured report; metrics unknown.")
    for eid, e in state["edges"].items():
        if e.get("proposal") or e.get("origin") or e.get("mechanism"):
            lines.append(
                f"{eid} {e['source']} -> {e['target']} [{e['decision']}] "
                f"from {e.get('job') or e.get('proposal') or 'human'}: "
                f"{e.get('hypothesis', e['reason'])}"
            )
            lines.append(
                f"  Origin: {e.get('origin', 'unknown')} | Kind: {e.get('mechanism', 'unknown')} "
                f"| Events: {e.get('source_events', '-')} | Parents: {e.get('parent_jobs', '-')}"
            )
            if e.get("falsification") and not e.get("job"):
                lines.append(f"  Falsify: {e['falsification']}")
            if e.get("job"):
                lines.append(
                    f"  Gain: {e['gain']} | Cost: {e['cost']} | Falsify: {e['falsification']}"
                )
    return "\n".join(lines)


def render(command: str, state: Row, history: Iterable[Row]) -> str:
    """Render a whitelisted view at one revision."""
    match command.split():
        case ["/help"]:
            return HELP
        case ["/graph"]:
            return _graph(state)
        case ["/pending"]:
            return _pending(state)
        case ["/research"]:
            return _research(state)
        case ["/compare", left, right] if left != right:
            if left not in state["visits"] or right not in state["visits"]:
                raise ValueError("Unknown visit. See /graph.")
        case _:
            raise ValueError(
                "Expected /graph, /pending, /research, /compare V1 V2 or /help."
            )

    evidence: dict[str, str] = {}
    for event in history:
        if event["seq"] > state["revision"]:
            break
        if event["kind"] in {"finished", "failed", "question"}:
            data = event["data"]
            evidence[data["job"]] = "\n".join(
                data[key] for key in ("error", "answer", "text") if data.get(key)
            )
    lines = [_comparison(state, left, right)]
    for key in (left, right):
        visit = state["visits"][key]
        lines.extend(
            (
                f"{key} {visit['node']} [{visit['status']}] {visit['goal']}",
                f"  storage: {visit.get('storage', 'live')}",
                f"  Code: {_lineage(state, visit)}",
                f"  base: {visit['base']}  candidate: {visit.get('candidate') or '-'}",
            )
        )
        for jid, job in state["jobs"].items():
            if job["visit"] == key:
                lines.append(f"  {jid} {job['role']} [{job['status']}]")
                if job.get("report"):
                    report = json.loads(job["report"])
                    lines.extend(
                        [
                            f"    Self-reported: {report['finding']}",
                            f"    Evidence: {report['evidence']}",
                            "    Metrics: " + _values(report["metrics"]),
                        ]
                    )
                elif job.get("measurement"):
                    record = json.loads(job["measurement"])
                    lines.extend(
                        [
                            textwrap.indent(evidence[jid].rstrip(), "    "),
                            f"    Protocol: {record['protocol']}",
                            f"    Evidence: {record['evidence']}",
                            "    Metrics: " + _values(record["metrics"]),
                        ]
                    )
                elif evidence.get(jid):
                    lines.extend("    " + line for line in evidence[jid].splitlines())
    return "\n".join(lines)
