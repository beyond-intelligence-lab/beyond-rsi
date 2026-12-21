# Beyond-RSI

Beyond-RSI lets you run branching experiments in a Git repository, compare
results, and publish verified changes.

In the `beyond` console, you set a goal with **A**, the agent you talk to.
**B**, the background conductor, explores paths toward that goal and assigns
work to agents in separate Git worktrees. Each experiment is a *visit* in
the research graph. A separate verifier checks a frozen commit, so you can
trace a result back to the code that produced it.

Use [`beyond`](prot/cli/beyond.1.scd) for interactive research or
[`hmz graph`](prot/cli/hmz-graph.1.scd) to script individual steps.

## Install

From the root of this checkout, use [uv](https://docs.astral.sh/uv/) to
set up Python 3.13+ and [Rust](https://rustup.rs/) to build CogAnchor.
You also need Git, a C compiler, Perl, Make, and on Linux, bubblewrap 0.5+.

```sh
uv sync --all-extras
cargo build -p coganchor
source .venv/bin/activate
export PATH="$PWD/target/debug:$PATH"
beyond doctor
```

For the default agent (`copilot-rsi/gpt-6.1-sol`), sign in to GitHub Copilot
CLI and add this entry to `~/.config/hmz/settings.toml`:

```toml
[clis.copilot-rsi]
command = ["copilot", "--acp"]
```

## Usage

### Open a research workspace

Run `beyond` at a committed Git root or in an empty directory to talk to A.
Use `beyond "your first task"` to start with a message, or
`beyond --repo ./project --workspace ./experiment` to choose a workspace.
The default is one workspace per repository under HMZ local state. An
explicit workspace stores only `.beyond.json`; graph history and sessions
stay in HMZ. Reopen with `beyond --workspace ./experiment`, `beyond --resume`
(last opened), or `beyond --resume GRAPH` (including existing HMZ graphs).
In an interactive terminal, reopening shows up to eight recent exchanges
with A from the foreground chat, when available. It does not call the
model to reconstruct history, restore confirmations, unpause research or
replay tasks. Use `/quit` to leave.

In an interactive terminal A previews streamed text when available, then
renders the final reply as Markdown. The prompt shows B's state, running
jobs and context usage when reported. Press **Ctrl+T** at the prompt to
toggle the last eight tool titles without submitting your input. Use **Up**
and **Down** to browse up to eight nonempty inputs, including your messages
from the restored conversation. New submissions replace the oldest entries.
Down past the newest entry restores your unfinished draft and cursor.
**Left** and **Right** move across characters and line breaks, including
while A replies. Typing and pasting insert at the cursor; Backspace
removes the character to its left and **Delete** removes the one to its right. **Ctrl+J**
inserts a newline. **Shift+Enter** also works if the terminal sends a
distinct key sequence. Terminals supporting bracketed paste keep a
multiline paste in one editable draft, including while A replies.
Press **Enter** to send the entire draft. **Esc** stops just A's foreground turn, keeping the chat
and draft. **Enter** with a nonempty line interrupts A and submits the
new input. Interrupted replies cannot arm a confirmation. **Ctrl+C** exits
the console. Neither shortcut stops B or its workers.
Proposed writes always stay visible and require
explicit confirmation. Piped and JSON output omit the temporary frames.

Run `beyond doctor` to check the local daemon and launch a read-only sandbox
without invoking a model or opening a workspace. On Linux, new controllers
prefer a compatible `bwrap` (bubblewrap 0.5+) in the Python environment's
`bin` directory. Otherwise they use system discovery. If the probe reports
an old version, install a compatible bubblewrap and let existing controllers
exit when idle before retrying. This probe does not test Copilot sign-in.

### Guide exploration

Open `hmz graph console GRAPH` for an existing local graph (default agent
`copilot-rsi/gpt-6.1-sol`, override with `--agent`). The terminal status
line shows A's configured model and reasoning effort (`default` if unspecified),
and B's when active and different. Ask A about the graph
or tell it to guide B. The console shows proposed actions in order with
their scope, arguments and planning limits. Type `y`, `yes`, `是` or `确认`
to execute, or `n`, `no`, `否` or `取消` to cancel. Case and surrounding
whitespace are ignored. A typo or blank line keeps the plan pending.
For machine-readable output use `hmz graph console GRAPH --json`.
Console proposals default to **100 decisions** unless you specify a
budget (for example, `explore for 300 steps`) or request continuous exploration.
Check the limits shown before confirming. B can finish earlier. If B
stops before you confirm guidance, starting a new exploration requires
fresh confirmation. The console keeps the latest 20 errors, including
the original error text, in `errors` in
`${XDG_STATE_HOME:-$HOME/.local/state}/hmz/console/GRAPH.json`.
During exploration, B can wait for a decision without polling the model.
Malformed plans receive corrective feedback without copying the bad action
back into the next state summary. After two consecutive invalid plans, B
retries in a fresh session with the same goal, guidance and remaining budget.
Wrapped empty `wait` and `done` responses
are recognized. A blocked stop (`{"op":"done","params":{"blocked":"reason"}}`)
ends as failed with its reason, not as successful completion. The dispatcher
never guesses write parameters from free text. After five consecutive invalid
plans, B stops planning and reports why immediately. While existing jobs
drain, `status` shows `draining`, the reason and the intended final status.
Resolve decisions and resume paused work as needed. Guidance and a new
exploration must wait until the current run ends.
Check `/graph` for the reason and `/pending` for decisions.
Ask A to show the graph, list pending decisions or compare visits. For
the same views without a model call, enter `/graph`, `/pending` or
`/compare V1 V2`. `/help` lists the controls. You can inspect these views
while a write plan awaits confirmation.
In an interactive terminal, `/graph` shows B's step budget, pending reviews
and the research tree. Each visit separates code provenance and recent jobs
from outgoing paths. Failed assignments appear even if no job started.
With `user` or `b-first`, path proposals from B and workers appear as review cards on
opening and when the console becomes idle. Their IDs stay beside the
prompt until selected or rejected, even after a progress report.
The prompt also tracks unanswered questions, graph and branch pauses,
queued or interrupted tasks and stopped explorations. `/pending` shows
the same severity labels as the notification cards: `STATUS` for automatic
queueing and progress, `WARNING` for decisions, pauses or blocked experiments,
and `ERROR` for failures and interruptions. Each notice says
who can act: answer user questions, retry B's decisions with `resolve`,
or resume the paused scope. Approving a path does not lift a pause.
Redirected output stays compact.

### Compare experiments

`/research` shows self-reported metrics, evidence, hypotheses and compressed
storage. A worker may return `HMZ_RESULT:` followed by JSON matching
`prot/daemon/schemas/research-result.schema.json`. At most four proposals
per job become deferred edges. In `b-only` (default), the exploration
conductor selects, defers or rejects proposals with a recorded reason,
including its own proposals. It cannot override a human decision.
Every proposal along a path must be selected before traversal. Other
policies require human selection, even for paths previously selected by B.
Use `hmz graph archive GRAPH VISIT` on an idle completed visit to verify
and save a binary patch before releasing its worktree; `hmz graph restore
GRAPH VISIT` restores Git file content, not staging or timestamps. Remove
ignored build products yourself first. The 64 MiB quota covers distinct
compressed patches only, not repository objects, checkouts or graph history.

To branch from an unpublished candidate, use e.g. `hmz graph visit demo
fusion "Fuse transforms" --via E2 --from-job J3`. The selected edge must
target `fusion`; the job must be a completed verification in this graph.
Even rejected candidates can seed experiments. Omitting `--from-job` uses
the shared tip. Children start unverified. Publishing requires a fresh
verification and a fast-forward from the unchanged shared tip.

A verification session that actually measured the candidate can append
`HMZ_MEASURE: {"protocol":"FP32 v1 median ms","evidence":"trace #7","metrics":{"median_ms":12.5}}`
on its own line. `/research` shows the source job and
measurement; `/compare V2 V3` pairs common metrics only on matching protocols
and known matching environment fingerprints for current verified commits.
Device allocations must match. For `on-demand`, all commands in a job
must resolve to one allocation, not just the same request string.
These remain session reports, not independent proof of the underlying data.

### Track usage and resume conversations

After five idle seconds the terminal reports human questions, failures,
then progress. `/usage` shows graph totals, roles, visits, exploration runs
and the latest budget. Cached input is a share of input tokens, not extra
tokens. Native session totals, context and fallback estimates are separate.
The footer refreshes reported AI credits (AIC) in the background. Only local
Copilot sessions registered to this graph count, once each. Partial billing
is a subtotal, not a quota; unavailable billing is not zero. Shared planner
sessions that cannot be attributed to one run appear under `shared`.
Copilot and Codex keep separate A chats
and a planning chat per graph and agent. Their own harness settings govern
auto-compaction, even without counters. `/compact` requests native foreground
compaction. Other agents use local excerpts at 8192 estimated retained tokens.
`/quit` leaves B running. Local memory and pending notices survive exit.

### Configure a graph

Use `hmz graph` on a machine with Git and CogAnchor. Each visit has a detached
worktree. Work and verification use separate chats; verification reads a frozen
commit, not the worker's live directory. The graph branch shares code, `docs/`
and `tools/` across subsequent visits. Only committed input is used.

Before the first job, pin a local profile with e.g.
`hmz graph configure demo --cuda /usr/local/cuda-12.4 --gpu 0 --vram 8192 --cpu 4 --ram 8192`.
The daemon resolves the GPU to its UUID, disables TF32 for CUDA jobs,
checks the toolchain fingerprint and reserves capacity for both work and
verification. `--python /absolute/venv` selects a Python environment.
Reservations coordinate configured jobs on this daemon, not external processes.
Configured jobs receive the visit baseline's `prompts/work.md` or
`prompts/verify.md`, `docs/memory.md` (each at most 8192 bytes), and the
first 64 tracked tool names. Review and publish edits before new visits use them.

### How a research graph grows

Suppose the goal is to cut median latency below 8 ms without changing the
output. The numbers below are illustrative. Solid arrows between visits
show selected paths. The dotted arrow marks a proposal with no worktree
or measurements yet.

```mermaid
flowchart TD
    V1["V1: Baseline<br/>10.0 ms, published"]
    V1 -->|E1: Fuse kernels| V2["V2: Fusion<br/>8.4 ms, verified"]
    V1 -->|E2: Change layout| V3["V3: New layout<br/>Rejected: output mismatch"]
    V1 -.->|E3: Try batching| P["Deferred proposal<br/>No visit yet"]
    V2 -->|E4: Tune tile size| V4["V4: Tuned fusion<br/>7.6 ms, verified"]
    V4 -->|Manual publish| T["New shared tip"]
```

1. **Establish the baseline.** Verify V1 and publish it to the local graph
   branch. Keep the inputs, correctness check, timing protocol and GPU fixed.
2. **Explore alternatives.** Select E1 and E2 and create V2 and V3 from
   the same published baseline. They can run independently. Defer E3 until
   you know whether batching is worth exploring. Under `b-only`, B can
   select proposals; human decisions take precedence.
3. **Extend the promising candidate.** V3 fails correctness. V2 passes but
   misses the latency target. Select E4 and start V4 from V2's unpublished
   code. If `J6` verified V2 and E4 targets `tiling`, use:

   ```sh
   hmz graph visit demo tiling "Tune tile size" --via E4 --from-job J6
   ```

   `--via` records **why** the experiment exists. `--from-job` chooses
   **which code** it starts from. Without it, V4 would start from V1, the
   shared tip, not V2. V4 inherits neither the verdict nor the measurements.
4. **Verify and publish.** Check V4 independently and compare it with V1
   using `/compare V1 V4`. If the shared tip is unchanged and can fast-forward
   to V4, `hmz graph publish demo V4` makes V4 the baseline for the next round.

### Work locks and device leases

Two workers can safely edit different worktrees yet still interfere with
each other's GPU measurements. Choose the two controls independently:

| Control | Scope | When to use it |
| --- | --- | --- |
| `--lock V2` | Same resource name anywhere in one graph | Use the same name for overlapping edits. While one worker holds it, the graph refuses another `work` request with that name. |
| `--devices none` | One job | Build or edit without reserving a device. CUDA is hidden. |
| `--devices shared:gpu:0` | GPU 0 across graphs on the same daemon | Run compatible correctness checks concurrently. |
| `--devices exclusive:gpu:0` | GPU 0 and all its subpaths on that daemon | Measure latency or profile without other participating jobs on that GPU. |
| `--devices on-demand` | One foreground command at a time | Acquire a lease with `hmz device run` and release it when the command exits. |

For example, B can schedule the two branches above as follows, assuming
enough CPU and memory. Each column is a phase, not a fixed time interval.

| Visit | Prepare | Check outputs | Measure latency |
| --- | --- | --- | --- |
| V2 | Build with `--lock V2` and `--devices none` | Share GPU 0 with V3 | Verify on GPU 0 exclusively |
| V3 | Build with `--lock V3` and `--devices none` | Share GPU 0 with V2 | Skip timing after the mismatch |

If V2 requests exclusive access while V3 is still checking outputs, B's
queue waits for the last shared holder to release GPU 0. A direct
`hmz graph verify` request instead fails on conflict. Work on GPU 1 can
continue. A work lock alone never reserves a GPU, and a device lease
does not protect files.

#### Device scheduling examples

B receives device scheduling instructions on each exploration turn. See
the [device-locks skill](.claude/skills/device-locks/SKILL.md) for action
templates. By default `work` and `verify` hold `--devices` for one job.
Split preparation, correctness and timing across jobs, or use `on-demand`
to release a device between commands in the same job:

```sh
# New graph, before any jobs. Existing single-GPU profiles still work.
agent=copilot-rsi/gpt-6.1-sol
hmz graph configure demo --gpu 0,1 --cpu 4 --ram 8192
hmz graph work demo V1 "$agent" "Build only" --devices none --lock V1
hmz graph work demo V1 "$agent" "Check accuracy" --devices shared:gpu:0
hmz graph work demo V2 "$agent" "Smoke test" --devices shared:gpu:0
hmz graph verify demo V1 "$agent" "Measure latency" --devices exclusive:gpu:0
hmz graph work demo V2 "$agent" "Test core 2" --devices exclusive:xpu:npu0/core/2
hmz graph work demo V2 "$agent" "ADB smoke test" --devices shared:remote:phone-a
hmz graph verify demo V2 "$agent" "HTTP benchmark" --devices exclusive:remote:phone-a
hmz graph work demo V3 "$agent" "Build, check, measure and analyze" --devices on-demand
```

Inside that last job, run foreground commands (no background children):

```sh
hmz device status
hmz device run --devices shared:gpu:any -- ./accuracy
hmz device run --devices exclusive:gpu:0 -- ./benchmark
```

`gpu:any` as the sole request selects one eligible GPU from the graph
profile, preferring fewer holders. Pin the same UUID for comparisons.
`on-demand` hides CUDA outside commands. An existing job lease is reused,
never upgraded. Commands can narrow a lease to a subpath. Within a fixed
job, `gpu:any` balances across eligible whole GPUs in that grant only.
Conflicting commands wait for each other. `HMZ_DEVICE_CONTEXT` provides
graph, job, devices and gpu_allowlist as JSON. B defaults to approving
experiments within the authorized scope. Daemon leases are the only internal
device coordination mechanism. Honor explicit, traceable site restrictions
that apply, but require no additional clearance or proof of non-interference
otherwise. This does not approve a result or authorize publication.
The daemon records the resolved leases and
command exit codes on job settlement, not command arguments or credentials.

`worked` means the worker returned, not that an experiment succeeded.
In `HMZ_RESULT`, use `outcome` = `success`, `negative`, `partial` or
`blocked`. The last two require a `reason` and `checkpoint`. B should
repair the prerequisite or move on instead of repeating the same task.
See `/pending` for current blockers and `/research` for reported outcomes;
legacy reports without an outcome are unknown, not evidence of success.

Use the same whole-machine alias for ADB, HTTP and SSH. No connection is
opened by a lease. Local subpaths coordinate jobs but do not bind hardware.
Specify multiple leases separated by commas for atomic admission. Direct
calls refuse conflicts; B's queue waits in order among conflicting requests.
`/pending` shows leases and blockers. Other devices can proceed. `none`
hides CUDA. With configured GPUs, B must specify `devices` on every
exploration job. Manual calls default to `auto`: all configured GPUs
exclusive, or unmanaged without a profile. A queued exclusive request
keeps its place ahead of later readers during temporary capacity pressure.
Only jobs using the same daemon participate. They need no additional
lock file between visits; external device users need separate coordination.

### Example graph

```sh
repo=$(mktemp -d)
graph=demo-$$
agent=copilot-rsi/gpt-6.1-sol
hmz graph init "$graph" "$repo"
hmz graph visit "$graph" baseline "Add an addition example"
hmz graph work "$graph" V1 "$agent" "Write tools/add.py printing 2+3 and document it in docs/result.md"
hmz graph verify "$graph" V1 "$agent" "Independently check that the script prints 5 and the docs agree"
# Check for status verified before publishing.
hmz graph publish "$graph" V1
git -C "$repo" ls-tree -r "hmz/$graph"
hmz graph edge "$graph" V1 extend "Try a second example" selected
hmz graph visit "$graph" extend "Extend the verified example" --via E1
hmz graph show "$graph"
hmz graph history "$graph"
```

### Verify and recover results

The ACP adapter excludes Copilot's untagged connector startup notice from
the reply. Progress text may precede or follow a standalone `PASS <commit>`
or an `HMZ_` record. Use one unquoted, top-level marker outside code;
the JSON payload may span lines or follow the marker in a JSON fence.
Verification requires the exact candidate ID and rejects duplicate or
conflicting verdicts. Quoted examples and inline or fenced code are not
verdicts. A heading or emphasized `FAIL` vetoes acceptance; formatted
`PASS` cannot grant it. Supply only one JSON object per marker.
If a job reply fails parsing or validation, `hmz graph history` retains
the original reply and the specific error together. A stopped turn or a
final standalone `Info: Operation cancelled by user` fails the job even
after a partial `PASS`, report or question. `/reconcile` flags historical
cancellations for inspection only. Check the worktree before resuming.
The daemon and each runner load chat record modules before handling
concurrent requests. Only a module-lock deadlock during that import gets
one retry. `/pending` distinguishes a failed job without a recorded
chat from an experiment that ran and failed.
The next job on a failed visit receives a bounded failure summary and
partial reply for inspection, not acceptance, along with the previous
assignment and latest checkpoint when available. Name prior jobs in a task
to supply their recorded replies directly from this graph, without running a
nested daemon client. Workers, verifiers and B decisions receive up to eight
referenced jobs (8192 characters per reply, 24576 total for direct references).
Nearby job excerpts and failure error summaries retain up to 2000 characters each.
Truncation is explicit; failed turns provide inspection-only partial replies.
Agents can read the same
graph's repository, docs, tools, and evidence across visit and verification
checkouts. Other checkouts can change; verify against the assigned snapshot.
Workers edit only their own checkout. Use graph records supplied by the
daemon rather than scanning unrelated sessions or protected stores. Verifiers run
read-only checks in memory and return their report in the reply. If a
script must be saved, create it in a work job before verification.

On startup, `beyond` and `hmz graph console` check recorded replies for
missed results without changing the graph. Use `/reconcile` to inspect
them, then `/reconcile J4` (substitute the job ID) and confirm separately
with `y`, or cancel with `n`. Each confirmation appends one correction;
if the graph changed, preview again. Recovered proposals follow the same
selection policy. Only the latest verification on a live, unpublished visit can
be corrected for the same candidate. Stale or conflicting results are for
inspection only. Recovery never runs an agent, publishes or restarts B.

### Run and steer exploration

`hmz graph observe "$graph" "$agent" "What is blocked?"` gives A the current
summary. `hmz graph direct "$graph" "$agent" "Verify V1 and check the result is 5" --allow verify`
lets B launch a separate verifier instead of calling `graph verify` yourself.
Without `--allow` the conductor only replies. Continue either conversation
with `--chat CHAT` to refresh the summary on each turn.
`hmz graph observe "$graph" "$agent" "Report changes" --watch` checks for
changes every two seconds and calls the observer only on a new revision.
`hmz graph run "$graph" "$agent" "Improve the baseline" --steps 6`
authorizes up to six conductor turns, including verified publication.
Require published prerequisites with `visit ... --after V1,V2`.

For asynchronous exploration use the local daemon instead of `run`:

```sh
hmz graph explore "$graph" "$agent" "Propose two paths from V1, then wait for my choice" --steps 12
hmz graph status "$graph" --json
hmz graph decide "$graph" E1 selected "Try this path first"
hmz graph steer "$graph" "Follow E1, measure the result, verify and finish"
```

Use actual edge IDs from `status`. `explore` returns immediately. Only the
conductor and observer are specialized; queued jobs use the same agent spec
in fresh sessions. New explorations count decisions, including invalid plans.
Waiting and superseded plans consume no steps. Waiting suspends B until a
relevant event or deadline; actual model calls still cost tokens. Historical
runs keep their original turn counts.

```sh
hmz graph explore "$graph" "$agent" "Continue from recorded checkpoints" --continuous --max-seconds 7200 --max-tokens 500000
hmz graph status "$graph"
hmz graph stop "$graph"
```

`--continuous` replaces `--steps` and removes only the decision limit.
B can finish, report a blocker or trip the invalid-plan safeguard.
The optional elapsed-time and reported-token budgets are independent.
Time includes pauses. Tokens include B, decisions, workers and verifiers
in this run, not A. If the provider cannot report usage, a requested token
budget stops dispatch with an error. All three limits stop new assignments
but let queued and running jobs finish. Resume paused branches if needed.
During `finalizing`, B has up to three additional calls to review the results,
decide existing proposals under the current policy and record a summary and
checkpoint. New work, verification, visits and edges are refused with budget
feedback. Check `/graph` or `hmz graph status` for the handoff.
These are soft caps: already issued work and finalization can exceed the
time and token limits. Finalization tokens count toward reported usage,
not decision steps. `stop` cancels queued work and skips further finalization;
started jobs still finish. Use `pause` for a reversible hold.

`pause GRAPH --visit V2` holds that branch without interrupting open turns;
`resume GRAPH --visit V2` releases it. `status` needs no model. A stopped
daemon leaves interrupted runs for inspection, not automatic replay.
Publication is manual: check `verified` and use `hmz graph publish GRAPH VISIT`.

### Handle decisions and interruptions

Workers and verifiers can reply `HMZ_ASK: ...` to release resources and
request a decision. For `HMZ_ASK:` and `HMZ_ANSWER:`, all remaining lines
belong to the question or decision, including any qualifications.
`hmz graph feedback "$graph" b-only --conductor "$agent"`
keeps decisions autonomous (default). Simple permission requests are granted
locally within existing permissions. For choices and open questions, B uses
related results and verification evidence to decide. If it fails, abstains or
defers to a human, the next job is instructed to choose independently and
check missing evidence. Answering a worker question never selects an edge or publishes a commit.
`b-first` escalates abstentions to the user, and `user` goes straight to the user.
Use `hmz graph questions "$graph"`, `hmz graph resolve "$graph" Q1` to resolve
an old blocked B question without restarting exploration, or `hmz graph answer "$graph" Q1 "Use FP32"`
for a user question. `ABSTAIN` with an explanation is still an abstention,
even after `HMZ_ANSWER:`. Fallback and escalated decisions retain the original
answer and error in graph history. Decisions are included in subsequent jobs on that visit.
After a verifier asks, repeat `verify` to check the same frozen commit,
even if the original worktree has changed.
`hmz graph recover "$graph" J1` marks a stopped orphan failed without
replaying side effects. Copilot ACP can use `GITHUB_COPILOT_TOKEN` exported
in the daemon's startup environment when `COPILOT_GITHUB_TOKEN` is absent.
`hmz graph pause` blocks new work; use `hmz chat stop CHAT` for a running
turn. Concurrent workers in a visit must edit disjoint files or use the same
`--lock NAME` (busy requests are refused). Keep `hmz/GRAPH` unchecked out.
If another visit has published, start a fresh visit and reverify against
the new base. Worktrees and events are retained locally.

## Contributing

Issues and pull requests are welcome. Follow the [repository guidelines](AGENTS.md)
and keep interface changes in sync with the [protocols](prot/).

## License

[Apache-2.0](LICENSE) &copy; Humanfia
