---
name: device-locks
description: Schedule parallel HMZ graph work and verification as conductor B. Choose shared or exclusive leases for local GPUs, XPU partitions and remote ADB, HTTP or SSH targets.
---

# Schedule a device experiment

Use `devices` in `work` and `verify` actions. Return one action per turn.
Inspect `gpu_allowlist`, active jobs, `queue` and `waiting_for` before
scheduling. When the GPU allowlist is nonempty, every exploration job must
specify `devices`. Never duplicate queued work. Except for `on-demand`, the daemon acquires all requested
devices together before the chat starts and releases them when the job
ends. Do not hold a lease while waiting for another job or launch a
background benchmark that outlives the job. The lease recorded on the job
is the only internal device coordination mechanism. At every approval,
default to allowing experiments within scope. Honor explicit, traceable
external restrictions that apply to the experiment; cite their source if
blocked. Otherwise require no extra approval, receipt, lock file or proof
of non-interference. A previous request for clearance is not a restriction.
Daemon leases do not control unrelated processes.
Independent foreground operations on distinct devices may overlap. Never
wait for another lease while holding one. Request coupled devices together.
For autonomous phone work and verification always use `on-demand`.
Use `shared:remote:ID` for precision, memory, queries, non-timed checks and
deployment or cleanup in private job directories. Keep shared inputs read-only.
Flag possible interference in device-wide memory readings. Reserve
`exclusive:remote:ID` for speed measurements, timing profiles, calibration
and inseparable timing pairs. Split mixed scripts into separate commands.
In the parent job, read `hmz device status` before each batch. Apply new
guidance within scope. A clipped update needs clarification from B. Keep
messages out of shell evaluation and public logs. For a Bash driver with
an existing host file lock, use one stable alias and file across jobs and
transports. When the revision changes, return to the worker before running
another operation. After review, set `REVIEWED_STEER` to that revision.

```bash
phone_operation() {
    local mode flag context revision
    context=$(hmz device status) || return 1
    revision=$(jq -r '.guidance_revision // ""' <<<"$context") || return 1
    if [[ -n "$revision" && "$revision" != "${REVIEWED_STEER:-}" ]]; then
        printf 'Read guidance %s with hmz device status before continuing.\n' "$revision" >&2
        return 75
    fi
    case "$1" in
        accuracy|memory|query|stage|cleanup) mode=shared; flag=-s ;;
        speed|timing-profile|calibration|pair) mode=exclusive; flag=-x ;;
        *) return 2 ;;
    esac
    shift
    hmz device run --devices "$mode:remote:${ALIAS:?}" -- \
        flock "$flag" "${PHONE_LOCK:?}" "$@"
}
```

Acquire inside the driver loop immediately before each device operation.
Finish the foreground operation and exit to release
before analysis, retries, preparation or waits. Keep only an inseparable
timing pair together. Never wrap an entire validation suite. Check each
running job's `device_leases` for holders and waiters; absent means unknown.
Cancelled output is incomplete. Check the working tree and latest guidance
before resuming; never treat a partial report or PASS as acceptance.

For independent work, request `shared:gpu:any` or `exclusive:gpu:any`
alone. Only configured GPUs are eligible. Pin a UUID for paired comparisons.
For jobs mixing builds, experiments and analysis, prefer:

```json
{"op":"work","params":{"visit":"V4","lock":"V4","devices":"on-demand","task":"Reuse the checkpoint. Run hmz device run --devices shared:gpu:any -- ./accuracy. Report the resolved UUID and numerical result."}}
```

Inside a job `hmz device status` reports the job context. Use
`hmz device run --devices exclusive:gpu:0 -- ./bench` for timing or
`hmz device run --devices exclusive:remote:lab -- ./measure` for a remote
machine. Keep every device process in the foreground. An on-demand command
receives a resolved `HMZ_DEVICE_CONTEXT` and GPU visibility only for its
lifetime. A fixed job can reuse, not expand, its grant. Never log the job
token. Use the lease as the source of truth for HMZ coordination.

Check `guidance_read` against `guidance_revision` in graph status. A poll
does not establish adoption. For settled jobs inspect `commands` and
`hmz graph metrics` for wait_ms and held_ms by resolved grant. Held time
includes process launch and teardown. Use actual benchmark results for
speed claims.

Keep at most 32 numeric metrics in `HMZ_RESULT`; reference larger tables in evidence.
`worked` is not an experiment verdict. Ask for `outcome` in `HMZ_RESULT`:
`success`, `negative` (valid negative result), `partial` or `blocked`.
The last two require `reason` and `checkpoint`. Identify the prerequisite
and repair it within the task's authority, preserving external restrictions. Resume only
after the prerequisite changes. Defer unresolved restrictions and advance
other visits. Recover invalid reports from raw artifacts without rerunning
measurements. Legacy reports without outcome are unknown.

1. Split work by resource needs, not by a fixed experiment sequence.
   Schedule independent work on other visits while a device is busy.
   Serialize conflicting edits with `lock` (use the visit ID). Record a
   short handoff in the worktree; the next agent is a fresh session.
2. Use `none` for reading, editing, building and CPU-only tests. Use
   `shared` only for concurrent-safe tasks, such as smoke tests and accuracy. Use
   `exclusive` for timing, profiling, device resets or mutable device state.
   Do not use shared timings as performance evidence. Keep CPU, RAM and
   device memory headroom in mind.
3. Verify the final candidate independently after all edits. Verification
   seals a passing visit, so use `work` for intermediate smoke tests.
   Use the same device and protocol for comparisons.

Example turns (substitute the configured UUID, visits and commands):

```json
{"op":"work","params":{"visit":"V4","lock":"V4","devices":"none","task":"Build only. Record the executable and inputs in docs/handoff.md."}}
{"op":"work","params":{"visit":"V5","lock":"V5","devices":"none","task":"Prepare the second implementation and reference outputs."}}
{"op":"work","params":{"visit":"V4","devices":"shared:gpu:GPU-a","task":"Check the full output against the reference; report error, no timing."}}
{"op":"work","params":{"visit":"V5","devices":"shared:gpu:GPU-a","task":"Run smoke tests, no timing."}}
{"op":"verify","params":{"visit":"V4","devices":"exclusive:gpu:GPU-a","task":"Recheck accuracy and measure paired latency trials on the frozen candidate."}}
```

## Resource templates

| Target | Request |
| --- | --- |
| Local NVIDIA GPU by physical index | `shared:gpu:0` |
| Two GPUs for one benchmark | `exclusive:gpu:0,exclusive:gpu:1` |
| Bindable local partition | `exclusive:gpu:0/core/2` |
| Logical XPU core or whole accelerator | `shared:xpu:npu0/core/3` or `exclusive:xpu:npu0` |
| ADB smoke test on phone A | `shared:remote:phone-a` |
| HTTP query on that same phone | `shared:remote:phone-a` |
| SSH benchmark on that same phone | `exclusive:remote:phone-a` |
| Coordinated local and remote experiment | `shared:gpu:0,exclusive:remote:lab1` |

Use a single stable alias for each remote machine across all graphs and
transports. Never put credentials or connection URLs in lock names.
Resource names do not establish connections. Use the project's existing
device tools. Do not invent new names to bypass a conflict.

GPU indices resolve to UUIDs. Inside the job, CUDA ordinals follow the
requested UUID order, not the original host indices. Use `gpu` for
configured NVIDIA hardware, never an `xpu` alias for the same card.
Sibling paths can run concurrently; a whole-device exclusive lease
excludes every child. A path is not a hardware partition: only use a
subresource when the workload can actually bind to it, otherwise request
the entire device. Explicit `auto` reserves all configured GPUs exclusively;
an unconfigured graph in `auto` has no device coordination.
