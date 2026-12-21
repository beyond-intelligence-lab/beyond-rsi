# Beyond-RSI

Beyond-RSI lets you explore several ways to improve a Git project, compare
the evidence, and choose which change becomes the next baseline.

You talk to **Agent A** in the `beyond` console. A explains the research
graph and proposes actions for you to confirm. **Agent B** coordinates
experiments in the background. Workers try changes in separate Git
worktrees, and independent verifiers check frozen copies of the code.

## Install

For a source checkout, install Git, [uv](https://docs.astral.sh/uv/),
[Rust](https://rustup.rs/), a C compiler, Perl and Make. On Linux, install
bubblewrap 0.5 or later. From the checkout root, use uv to sync the Python
3.13+ environment with all extras, build the CogAnchor package with Cargo,
and put the virtual environment and Cargo build output on your `PATH`.

Make sure the default agent (`copilot-rsi/gpt-6.1-sol`) is configured and
signed in. Check that the local service and read-only sandbox can start:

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

A *visit* is one experiment. A *path* is an idea for what to try next.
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

| Phase | V2: Fusion | V3: New layout |
| --- | --- | --- |
| Build | Edit and build without a GPU | Build independently without a GPU |
| Check outputs | Share GPU 0 | Share GPU 0 |
| V2 requests timing | Wait for V3 to release GPU 0 | Finish the check and report the mismatch |
| Measure | Use GPU 0 exclusively | Skip timing because correctness failed |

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

## Contributing

Issues and pull requests are welcome. Follow the [repository guidelines](AGENTS.md)
and keep interface changes in sync with the [protocols](prot/).

## License

[Apache-2.0](LICENSE) &copy; Humanfia
