# Beyond-RSI

Beyond-RSI is a graph-based research system for large-scale RSI fan-out.
It turns one recursive self-improvement goal into parallel experiments,
compares their results, and lets you choose which verified change becomes
the next baseline.

## Architecture

### 1. People, agents and the research graph

You set the goal with **Agent A**. After you confirm the plan, **Agent B**
chooses which paths to explore and assigns jobs to workers and verifiers.
Agents run jobs on **visits**, not on nodes directly.

```mermaid
flowchart TD
    U["You"] <-->|Goals, evidence and approvals| A["Agent A · Console"]
    A -->|Confirmed plan| B["Agent B · Conductor"]
    subgraph G["Research graph"]
        V1["V1 · Baseline visit"]
        V1 -->|E1 · Selected| N1["Node · Kernel fusion"]
        V1 -.->|E3 · Deferred| N2["Node · Batching"]
        N1 --> V2["V2 · First attempt"]
        N1 --> V5["V5 · Later attempt"]
    end
    B -->|Selects paths and creates visits| G
    G -->|Progress and decisions| A
    V2 --> J1["Work job · Worker agent"]
    V2 --> J2["Verification job · Verifier agent"]
    V5 --> J3["Work job · Another worker"]
    J2 -->|Verdict guides next step| B
```

A **node** names a research direction. An **edge** records why it is worth
trying and whether it was selected, deferred or rejected. A deferred edge
can remain in the graph without starting a job.

A **visit** is one attempt at a node. Here, V2 and V5 try kernel fusion
independently. Each has its own worktree and can accumulate multiple jobs.
Each job gets a fresh agent session. Workers on V2 share its worktree;
once they finish, a verifier checks a frozen copy in a separate checkout.
The job results stay with V2 even after those sessions end.

### 2. Agents, tools and persistent state

```mermaid
flowchart TD
    S["Skills · Device scheduling"] -.->|Guide planning| B["Agent B"]
    B --> Q["Scheduler · Work locks and device leases"]
    Q --> W["Worker agent"]
    Q --> V["Verifier agent"]
    W -->|Edits| D["Visit worktree"]
    D -->|Snapshot after work| C["Frozen Git commit"]
    V -->|Checks read-only| C
    W & V -->|Run| T["Project tools · Tests and benchmarks"]
    subgraph P["Persistent local state"]
        H["Graph history<br/>Paths, jobs, decisions and evidence"]
        R["Git branch<br/>Shared code, docs and tools"]
        M["Console memory<br/>Recent context and pending notices"]
    end
    W & V -->|Reports and verdicts| H
    C -->|Verified and published by you| R
    H -->|Previous results| B
    A["Agent A"] <-->|Save and resume| M
    H -->|Progress| A
```

**Git preserves the work.** A visit starts from the shared branch by
default. Publishing a verified commit makes its code, documentation and
tools available to future visits. An unpublished candidate can also seed
a new visit without moving the shared branch. For a completed, idle visit,
you can ask A to archive the worktree as a compressed patch and restore
its files later.

**Local history preserves the evidence for each path.** The graph
records proposals, decisions, job reports and verification results separately
from Git. B can use that evidence even when a candidate was never published.
Locks and device leases end with the work; they are not permanent reservations.

**The workspace points to the graph.** An explicit workspace stores a
`.beyond.json` file that identifies the graph. The history and A's console
memory stay in local state, not in that file. Reopening the workspace
reconnects you to those records without rerunning experiments.

## Install

For a source checkout, install Git, [uv](https://docs.astral.sh/uv/),
[Rust](https://rustup.rs/), a C compiler, Perl and Make. On Linux, install
bubblewrap 0.5 or later. From the checkout root, use uv to sync the Python
3.13+ environment with all extras, build the CogAnchor package with Cargo,
and put the virtual environment and Cargo build output on your `PATH`.

Configure and sign in to your chosen agent. Check that the local service
and read-only sandbox can start:

```sh
beyond doctor
```

This check does not open a workspace, call a model or test sign-in.

## Usage

### Start with a goal

Open a terminal at the root of a Git repository with at least one commit,
or in an empty directory for a new project. Experiments start from
committed code, so commit any changes you want included in the baseline.

```sh
beyond
```

The default is Copilot (`copilot-rsi/gpt-6.1-sol`). To use Codex instead,
choose a model available to your signed-in Codex CLI. For example:

```sh
beyond --agent codex/gpt-6.2-sol
```

Codex uses the machine's current login unless you choose a separate
account. To use a separate account, sign in to [ChatGPT](https://chatgpt.com/)
with that account. Under **Settings → Security**, enable **Device code login**
for Codex, Excel, PowerPoint and Word. If the option is missing or disabled
in a managed workspace, ask your workspace administrator to enable it.

Choose a local account name (here, `research`) and follow the sign-in prompts:

```sh
beyond --login-codex research
```

If Codex asks you to enable device code login, check the setting on the
account you're using in the browser, then rerun `beyond --login-codex research`.
Once sign-in succeeds, set the default for **new Codex graphs**:

```sh
beyond --codex-account research
beyond --agent codex/gpt-6.2-sol
```

`beyond --codex-account` shows the current default. Use
`beyond --codex-account local` to return to the machine login, or
`beyond --agent codex@research/gpt-6.2-sol` to select a named account
for one new graph. These settings do not change the default agent,
the machine login or existing graphs. An unavailable named account
does not fall back to the machine login.

The first selection binds the graph to one agent for A, B, workers and
verifiers. Reopening the workspace automatically reuses that agent.
Specifying a different agent, model, account or reasoning effort is refused.
Beyond-RSI also refuses to resume A or B if the saved chat is no longer read-only.
To try another model, create a separate workspace for the same repository.

For older graphs without a binding, Beyond-RSI infers the agent from the
graph history and saved console sessions. If they disagree, it refuses
to resume. If neither records an agent, the first selection binds the graph.
New workspaces always default to Copilot, even after a Codex session.

```sh
beyond --resume
```

`/usage` and the terminal footer show reported Copilot AIC or estimated
Codex Credits (`~`), not interchangeable units. Codex checks the public
[OpenAI Standard rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business)
on use every 24 hours without sending session data. Each token increment
keeps its original rates. `/usage` shows the last successful refresh and
flags stale cached rates. Unsupported speeds, unknown models and older
unpriced tokens are unavailable or partial, never assumed free. Estimates
do not account for included plan allowances or actual balance deductions.

Tell A what to improve, what must stay true, and when to stop. For example:

> Reduce median inference latency below 8 ms without changing the output.
> First measure the baseline. Then propose two approaches and wait for me
> to choose. Use at most 12 planning decisions. Don't publish anything.

You can also include the first message when you open the console:

```sh
beyond "Show me the current research graph and explain what is blocked."
```

**Review the plan before confirming.** A shows the proposed changes, their
scope and any planning limits. Reply `yes` to approve or `no` to cancel.
If the plan is wrong, cancel it and describe what to change. Approval
lets B carry out the agreed exploration without asking about every job.
The default exploration budget is 100 planning decisions, not 100 experiments.

### How a research graph grows

Type `/graph` in an interactive console to open a full-screen, read-only
browser. Each visit groups its outgoing **Paths**, its own **Jobs** and
any queued, failed or interrupted **Assignments** under separate headings.
Use **↑/↓** to select a visit, path or job and **Enter/→** to
open it. Inside a job or other leaf, **↑/↓** or **k/j** scrolls the
details one line at a time. **Esc/←** goes back one level or returns to the conversation at
the root. **q** exits from any level. **PgUp/PgDn** pages through the
details. The browser refreshes every two seconds; **r** refreshes immediately.
Live device rows show the job, visit, held or waiting time, device and
blocker. Open the job for the full list. An older daemon may report
unknown lease state; a running job does not necessarily hold a device.
Browsing never confirms a pending action. Piped and JSON output keep the
text tree.

A *node* is a hypothesis or independent goal. A *visit* is one attempt at it,
which can involve several jobs. A *path* records why another approach is worth trying.
The [built-in guide](hmz/src/hmz/model/graph_guides.py) gives agents these
definitions even in an empty repository. Use `work` for intermediate checks:
a passing `verify` seals the visit.

For open-ended goals, B considers 2-4 distinct hypotheses at the outset.
This is guidance, not a quota. Independent paths can start before the first
one finishes, subject to your instructions, path approvals and available
resources. They share evaluation criteria, tools and baselines. B shifts
effort as evidence comes in and favors on-demand leases when a worker
alternates between preparation and device use.

When useful, B aims for 3-5 independent workers, subject to your instructions,
resource limits and locks. A can report opportunities without dispatching work.
B sends the planning rules at the start of each exploration. In a continuing
session with context counters, subsequent turns send only changed graph rows.
A session change or observed context shrink restores the full briefing and
state. Finalization always uses the full state.

After a job finishes, B waits for its queue summary before planning again.
If a result arrives while B is deciding to stop, B reviews it first.
When the queue is idle, B reviews this run's work outcomes by visit, formal
verification results and deferred paths before stopping. A blocked experiment
is not a negative result, and a successful job is not a verified visit.
Reusable tools and reproducible negative findings can merit verification
without proving the original goal. Publication still requires human action.

In this example, solid arrows between visits show paths that were tried.
The dotted path is still just an idea. The timings are illustrative.

```mermaid
flowchart TD
    V1["V1: Baseline<br/>10.0 ms, published"]
    V1 -->|E1: Fuse kernels| V2["V2: Fusion<br/>8.4 ms, verified"]
    V1 -->|E2: Change layout| V3["V3: New layout<br/>Rejected: output mismatch"]
    V1 -.->|E3: Try batching| P["Deferred proposal<br/>No visit yet"]
    V2 -->|E4: Tune tile size| V4["V4: Tuned fusion<br/>7.6 ms, verified"]
    V4 -->|Manual publish| T["New shared baseline"]
```

Here is how to guide that exploration through A. Use the visit and job
IDs from your own graph.

**1. Establish a baseline.** Decide how to measure success before branching.

> Have B verify the baseline on GPU 0. Record the inputs, reference outputs,
> warm-up procedure and median latency. Show me the evidence before we branch.

Once the baseline is verified, ask A to publish V1 as the local baseline
and confirm the plan.

**2. Explore alternatives in parallel.** Paths can stay open without
consuming resources.

> Try kernel fusion and a new memory layout independently from V1. Keep
> batching for later. Use the same inputs and GPU as the baseline. Reject
> any candidate that changes the output, even if it runs faster.

**3. Build on an unpublished result.** A path explains why an experiment
exists, but does not by itself select the starting code. New visits start
from the published baseline by default.

> V2 passed but missed the target. Have B start the tiling experiment from
> the exact candidate verified in V2, not from V1. Show me which commit it
> used. Leave V3 aside and verify the new candidate independently.

**Combining two candidates.** In a separate experiment, use `--via E8`
for the selected proposal and `--from-job J14` for the starting checkout.
Add `--inputs adapt:J15,reference:J16` to record a second mechanism and
a reference. B still assigns the adaptation and the independent review.
Inspect `hmz graph status "$G" --json | jq '.lineage'` to see each
source commit and the resulting candidate. An adaptation has review
evidence only after the verifier reports the contributing job in
`HMZ_MEASURE.contributions` and the candidate passes review.

**4. Compare and publish.** V4 needs its own evidence. A worker finishing
does not mean the experiment passed.

> Compare V4 with V1. Check that the inputs, measurement procedure and
> device match. Show the correctness result and latency for each, and
> flag anything that makes the comparison unreliable.

If the measurements are comparable, 10.0 ms to 7.6 ms is a **24% reduction**
in median latency. To make V4 the starting point for future experiments:

> Publish V4 as the new baseline. If the shared baseline has moved, stop
> and tell me what changed instead.

Publishing advances the local research branch, not a remote repository.
If another visit has already advanced the branch, ask B through A to
repeat the change on the new baseline and verify it again.

### How locks keep experiments independent

Tell A **what can overlap and what must run alone**. For the two branches
above, you could say:

> Build V2 and V3 in parallel. Serialize edits to the same files within
> each visit. Let both branches share GPU 0 for correctness checks, but
> reserve the entire GPU exclusively for each timing run. Release it while
> building or analyzing results.

**Work locks protect edits.** Workers in the same visit share a worktree.
B can give conflicting edits the same lock name. Only one worker in the
graph can hold that name at a time. Workers editing disjoint files or
separate worktrees can proceed independently. A work lock reserves no GPU.

**Device leases coordinate hardware.** A shared lease lets compatible jobs
use the same device. An exclusive lease excludes other participating jobs
on that device, including its subresources. An on-demand lease lasts only
for the command that needs the device. None of these leases protects files.

For phone experiments, schedule `on-demand` and put the lease **inside**
the driver loop. Run precision, memory, queries and private staging with
`hmz device run --devices shared:remote:phone-a -- ./accuracy`.
Reserve `hmz device run --devices exclusive:remote:phone-a -- ./measure-pair`
for speed runs, timing profiles, calibration or one inseparable timing pair.
If another tool requires a file lock, take it inside the command using the
same file with `flock -s` for shared access and `flock -x` for timing.
Exit the command before scoring, waiting or preparing the next case.
Use the same phone alias for ADB and other transports. Do not wrap a
whole validation suite. The daemon cannot split a running command.

Between commands the parent worker can poll `hmz device status` for
updated guidance. A matching `guidance_read` and `guidance_revision`
shows the latest message was requested. Check the actual commands to
verify the change. After jobs finish, `hmz graph metrics "$G" --json`
separates lease waiting and holding time from experiment records.

In this example, two workers need to edit the same file in V2. V3 can
build independently. Read from top to bottom to see when each lock is free.

```mermaid
sequenceDiagram
    participant B as Agent B
    participant S as Scheduler
    participant F as V2 · Fusion
    participant L as V3 · New layout

    Note over B,L: Build without a GPU
    par Independent worktrees
        S->>F: Start worker 1 with the V2 edit lock
    and
        S->>L: Start build with the V3 edit lock
    end
    B->>S: Request worker 2 with the same V2 lock
    S-->>B: Lock busy, worker 2 cannot start
    F-->>S: Worker 1 finishes and releases V2 lock
    B->>S: Retry worker 2
    S->>F: Grant V2 lock to worker 2
    F-->>S: Finish edits and release V2 lock
    L-->>S: Finish build and release V3 lock

    Note over S,L: Both visits can check outputs on GPU 0
    S->>F: Grant shared GPU 0
    S->>L: Grant shared GPU 0
    F-->>S: Checks pass, release shared lease
    B->>S: Queue V2 verification with exclusive GPU 0
    Note over S,L: V2 waits while V3 still holds a shared lease
    L-->>S: Output mismatch, release shared lease
    S->>F: Grant exclusive GPU 0 to the verifier
    F-->>S: Report latency and release GPU 0
```

An exclusive request waiting in B's queue keeps its place ahead of later
conflicting requests. Work on other devices can continue. Leases only
coordinate jobs using the same local service, not unrelated processes.

> What's holding GPU 0? Show me which experiments are waiting and which
> CPU-only tasks can continue without affecting the benchmark.

### Steer an active run

| Goal | What to say to A |
| --- | --- |
| Check progress | "Show the research graph. Which visits are verified, blocked or still running?" |
| Change direction | "Have B prioritize memory use on V2. Keep the original correctness checks." |
| Review decisions | "List the pending proposals and explain what evidence supports each one." |
| Answer a question | "For Q1, use FP32. Keep all other measurement settings unchanged." |
| Pause one branch | "Pause V3. Let the other branches continue." |
| Resume a branch | "Resume V3 and tell me whether anything still blocks it." |
| Investigate failure | "Explain why V3 failed. Separate setup errors from incorrect results and suggest the smallest retry." |
| Stop exploration | "Stop this exploration and summarize completed work, unfinished jobs and the last checkpoint." |

Pausing prevents new work from starting in the paused scope. Stopping
cancels queued work but lets started jobs finish. If B has already stopped,
ask A to start a new exploration from the last checkpoint and review the
new plan.

### Monitor and interrupt from another terminal

Use the graph ID in the workspace's `.beyond.json`. These views read a
single snapshot without calling a model:

```sh
hmz graph summary GRAPH --json
hmz graph metrics GRAPH --json
```

`summary` separates graph-wide counts and accepted candidates from the
latest run's assignments, findings and blockers. `metrics` keeps worker
reports and verification measurements separate by job. Put at most 32
numeric metrics in a report and reference larger tables in its evidence.
Independent operations on different devices may overlap; never wait for
another lease while holding one.

`hmz graph stop GRAPH --force` also requests cancellation of this run's
open turns. It can escalate an ordinary stop. Check `hmz graph status GRAPH`
until stopped. Cancelled jobs are not experiment failures; old records
remain unchanged. Check external devices separately: cancelling a turn
does not guarantee that a remote process exited.

### Leave and return

Each repository gets a workspace by default. To keep a separate experiment
for the same project, choose a workspace when opening it:

```sh
beyond --repo ./project --workspace ./experiment
```

Press **Ctrl+C** to leave the console. This does not stop B. To reopen
the most recent workspace:

```sh
beyond --resume
```

To return to a specific workspace or a named graph, use either form:

```sh
beyond --workspace ./experiment
beyond --resume GRAPH
```

Reopening does not replay tasks, restore pending confirmations or unpause
research. Start by asking:

> What changed since I left? Summarize new evidence, outstanding decisions
> and remaining budget. Don't start new work yet.

### Manage the local daemon

`beyond daemon status` reports activity without starting a daemon.
`beyond daemon stop` stops planning across **all local graphs**, cancels queued
assignments and waits for started jobs to save their results. Another client
can start the daemon again. `beyond daemon restart` drains the same way, then
starts the installed version and checks that it answers. Neither command
replays explorations. Manage foreground and service daemons through their
original launcher.

## Contributing

Issues and pull requests are welcome. Follow the [repository guidelines](AGENTS.md)
and keep interface changes in sync with the [protocols](prot/).

## License

[Apache-2.0](LICENSE) &copy; Humanfia
