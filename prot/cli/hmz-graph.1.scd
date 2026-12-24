hmz-graph(1)

# NAME

hmz-graph - manage research visits and verified results

# SYNOPSIS

*hmz graph init* _GRAPH_ _REPO_

*hmz graph configure* _GRAPH_ [*--cuda* _DIR_] [*--gpu* _DEVICE_]
\[*--vram* _MIB_] [*--cpu* _COUNT_] [*--ram* _MIB_] [*--python* _DIR_]

*hmz graph show* _GRAPH_

*hmz graph explore* _GRAPH_ _AGENT_ _MESSAGE_ [*--steps* _N_ | *--continuous*]
\[*--max-seconds* _N_] [*--max-tokens* _N_]

*hmz graph stop* _GRAPH_ [*--force*]

*hmz graph metrics* _GRAPH_

*hmz graph summary* _GRAPH_

*hmz graph status* _GRAPH_

*hmz graph console* _GRAPH_ [*--agent* _AGENT_]

*hmz graph steer* _GRAPH_ _MESSAGE_

*hmz graph decide* _GRAPH_ _EDGE_ _DECISION_ _REASON_

*hmz graph history* _GRAPH_

*hmz graph observe* _GRAPH_ _AGENT_ _MESSAGE_ [*--chat* _CHAT_] [*--watch*]

*hmz graph run* _GRAPH_ _AGENT_ _MESSAGE_ *--steps* _N_ [*--chat* _CHAT_]

*hmz graph feedback* _GRAPH_ _POLICY_ [*--conductor* _AGENT_]

*hmz graph questions* _GRAPH_

*hmz graph answer* _GRAPH_ _QUESTION_ _REPLY_

*hmz graph resolve* _GRAPH_ _QUESTION_

*hmz graph recover* _GRAPH_ _JOB_

*hmz graph direct* _GRAPH_ _AGENT_ _MESSAGE_ [*--chat* _CHAT_] [*--allow* _OP_]

*hmz graph visit* _GRAPH_ _NODE_ _GOAL_ [*--via* _EDGE_] [*--after* _VISITS_] [*--from-job* _JOB_] [*--inputs* _LIST_]

*hmz graph edge* _GRAPH_ _SOURCE_ _TARGET_ _REASON_ _DECISION_
\[*--origin* _ROLE_] [*--source-events* _LIST_] [*--parent-jobs* _LIST_]
\[*--mechanism* _KIND_] [*--falsification* _TEST_]

*hmz graph work* _GRAPH_ _VISIT_ _AGENT_ _TASK_ [*--lock* _RESOURCE_] [*--devices* _REQUEST_]

*hmz graph verify* _GRAPH_ _VISIT_ _AGENT_ _TASK_ [*--devices* _REQUEST_]

*hmz graph publish* _GRAPH_ _VISIT_

*hmz graph archive* _GRAPH_ _VISIT_

*hmz graph restore* _GRAPH_ _VISIT_

*hmz graph pause* _GRAPH_ [*--visit* _VISIT_]

*hmz graph resume* _GRAPH_ [*--visit* _VISIT_]

# DESCRIPTION

Each graph uses one concrete agent specification across console, observer,
conductor, decisions, workers and verification. The first agent-bearing
operation binds an unbound graph. Reuse the same CLI, account, model and
effort (omitted effort equals auto), including for a continued chat.
Conflicts and mixed historical agents refuse agent operations, not inspection.
Legacy graphs inherit a unique agent from events and saved console sessions.

console is a local line-oriented session with A. Natural language reads
graph state and can propose explore, stop, steer, edge, decide, pause, resume,
answer, resolve, archive, restore and publish. Only a separate y, yes, 是
or 确认 confirms a displayed write plan. n, no, 否 or 取消 cancels it.
Ignore case and surrounding whitespace. Blank or unrecognized answers
leave the plan pending and prompt again without executing anything.
Plans run in order and stop on error without rollback.
Console exploration proposals default to 100 decisions unless the user
specifies another budget or continuous exploration. Stop requires a
separate confirmation for the same active run. Guidance requires an
active exploration with budget remaining. Starting another exploration requires a new confirmation;
approval to guide a run never authorizes starting a replacement.
Background reports are read-only: after five seconds idle, human decisions
precede failures and blocked decisions, then progress, FIFO within a class.
Console input takes precedence. Exit with /quit or EOF. /usage reports
native cumulative counters by session and totals across console, exploration
plans, decisions and jobs. Context occupancy is separate. Missing provider
data is not zero; A fallback estimates (UTF-8 bytes divided by three,
rounded up per message) are separate from native usage and billing.
/usage summarizes cumulative tokens, cached reads as a share of input,
and reported AI credits (AIC) for the graph, by role, visit and exploration,
with the latest run's budget. Unattributable cross-run usage is separate.
Only registered local Copilot sessions are read for actual billing. Count each
native session once, using cumulative totalNanoAiu (one billion per AIC),
not a sum of checkpoints or an estimate from tokens. Mark incomplete
coverage as partial and absent billing as unavailable. The terminal footer
shows the latest graph credit subtotal. Account-wide quotas are not included.
For Codex, include local sessions for the graph's bound account, including
a named account, never an unrelated provider or remote harness.
/usage and the footer show estimated Codex Credits, not AIC or actual
deductions, using the public OpenAI Plus, Pro and Business Standard speed
rate card. Check on use every 24 hours, cache the last valid rates and
show the last successful check and cache status. Apply rates to uncached
input, cached input and output once each at consumption; never reprice
historical usage. Unknown models, unsupported speeds and unpriced history
are unavailable, or partial when combined with priced usage.
Copilot and Codex retain separate foreground and background chats per
graph and agent. Auto-compaction follows the harness settings regardless
of metering. /compact uses the native command (requires advertisement for ACP).
Other agents use local excerpts at 8192 estimated retained tokens or /compact.
Copilot and Codex exploration reuse the planning chat for this graph and agent;
work, independent verification and decision chats remain isolated.
With --json emit one object per output with a text field.
Interactive terminals may preview the foreground reply incrementally,
render Markdown and show activity, tool summaries and graph status.
Previews never authorize or execute actions. Only the complete response
can present a confirmation. Redirected and JSON output omit live frames.

Console read-only views can be requested in natural language or entered
directly without a model call. /help lists commands. /graph shows visits,
edge fan-out and traversal, including deferred and rejected paths.
/pending lists unresolved questions by owner, held visits and outstanding
assignments. /compare V1 V2 compares two distinct existing visits, their
bases, candidates and recorded job outcomes, not inferred performance.
Invalid view arguments are reported locally. Direct views leave a pending
write confirmation intact; they never execute or confirm a plan.
/research shows per-visit job reports, evidence, proposed paths, archive
state and deduplicated patch storage. Metrics are claims, not verification.
/reconcile lists historical results missed by the current projection and
conflicts requiring inspection. Startup checks read-only and announces
findings without arming a confirmation. /reconcile JOB previews one
correction; a separate confirmation is required, never a model action.
During another pending confirmation only the read-only list is available.
Confirmation rechecks the graph revision, job and original finished event
and appends one reconciled event. Stale, duplicate or conflicting changes
are refused. Reports add only deduplicated deferred proposals. Verification
corrections require the latest job on a live unpublished visit and the
same exact candidate. Existing verification is never silently revoked.
Other discrepancies are inspection-only. No chat, task, publication,
selection, resume or exploration is started by reconciliation.
/research and /compare show code provenance separately from edges.
Verification may include one HMZ_MEASURE: JSON object conforming to
graph-measurement.schema.json. Invalid measurements fail the job.
Only current verified candidates with matching protocol and known matching
environment fingerprints are compared on common metric keys. Paired reports
must match device, input, parent, baseline binary and sample conditions.
For one remote device, shared staging plus exclusive timing is comparable
to the same exclusive timing grant. A shared grant alone cannot substantiate
remote speed claims. Values are
verification-session reports, not proof of reproduction or improvement.

GRAPH is a daemon-local name of 1-64 ASCII letters, digits, underscores or
hyphens. init uses the committed HEAD of an existing local repository root
or initializes an absent or empty absolute directory on the daemon machine.
The graph owns branch hmz/GRAPH. Do not check out that branch.

configure replaces the profile before the first job only. Returns profile
(string fields including fingerprint). show includes profile, empty when
not configured. Each work or verify on a configured graph reserves CPU
and RAM capacity and by default all configured GPU UUIDs exclusively on
this daemon. Both work and verify, including B assignments, accept devices.
Insufficient resources, changed tools or hardware,
and conflicting leases are refused before starting a chat. These are
admission limits, not OS isolation. Profiles without a GPU hide CUDA devices.
The baseline commit of each visit supplies optional UTF-8 files
prompts/work.md or prompts/verify.md and docs/memory.md (8192 bytes each),
and up to 64 tracked tool names under tools/. Changes become available on
new visits after publication. Job history includes the resolved prompt,
profile fingerprint, resolved devices and baseline. Unconfigured graphs
retain legacy behavior for auto.

Device leases are advisory, across graphs on one daemon, held for one job
and released on completion, failure or a question. Acquire the entire list
atomically. Shared leases coexist; an exclusive lease conflicts with all
overlapping leases. Parent and descendant paths overlap. Direct calls
refuse contention; queued assignments wait in order among conflicting
eligible requests, without blocking unrelated devices. Status includes
devices on new jobs and assignments and waiting_for on blocked assignments,
identifying the holder or earlier request for device contention.
Running jobs with device context include device_leases, a live array of
{devices, state, elapsed_seconds, waiting_for?}. Each held or waiting
entry measures whole seconds since acquisition or enqueue respectively.
waiting_for identifies the current blocker when known. An empty array
means no lease or request; absence on older daemons means unknown.
These snapshots do not advance the graph revision or enter job history.
For autonomous phone experiments use on-demand. Use shared remote access for
accuracy, memory, queries and job-private staging. Reserve exclusive access
for speed, timing profiles, calibration or one inseparable timing pair.
If a project also uses flock, match -s or -x inside the lease.
Release before analysis, unrelated work or waiting. Explicit fixed
job grants retain their original lifetime.
Independent foreground operations on distinct devices may overlap. Never
hold a lease while waiting for another; request coupled resources together.
On a graph with configured GPUs, B must supply devices explicitly for
each exploration work or verify action. Omission is an invalid plan and
receives corrective feedback. Direct commands still default to auto.

*on-demand* reserves CPU and RAM but hides CUDA until *hmz device run*
acquires a command lease. *shared:gpu:any* and *exclusive:gpu:any* as a
single request choose one eligible configured GPU, preferring fewer
holders then profile order. Jobs record the resolved UUID. Explicit
device jobs and configured jobs receive HMZ_DEVICE_CONTEXT (JSON graph,
job, devices, gpu_allowlist) and a private HMZ_DEVICE_TOKEN for the local
daemon. Command results are retained on settlement as commands (JSON array
of command ID, resolved devices, exit status or interrupted, wait_ms from
enqueue to admission and held_ms from admission to release, measured by the
daemon using a monotonic clock. These do not measure kernel time. Historical
records may omit durations. Assigned device jobs may poll active guidance.
guidance_revision is the latest offered event and guidance_read the latest
polled revision, including on settlement. See *hmz-device*(1).

visit creates a detached worktree from the graph tip by default, returning its path
and a V-number. Repeating NODE creates a new visit. edge records a path
from a visit or an edge to a node with its reason and decision (selected,
deferred or rejected), returning an E-number. Only selected edges to
NODE may be traversed.

show and status expose lineage as directed parent/child Visit links with
job, frozen candidate and mode. inherit records checkout. apply and adapt
are declarations until a verified current candidate explicitly reports
contributions keyed by those Job IDs. Such links include review_job, result
and evidence. reference is context only. No link merges a patch or inherits a
verdict. /graph and /research show forward and reverse references.

B and assigned workers receive bounded read-only Markdown references from
direct agents/ links in the graph base AGENTS.md. At most six regular files
are included, each at most 64 KiB and 12288 characters, with gaps marked.

Workers may include one HMZ_RESULT: followed by a JSON object conforming to
research-result.schema.json. Reports are unverified and attached to their
job. Invalid reports fail the job. Up to four proposals per job become
deferred edges, deduplicated by source visit and normalized target.
Autonomous exploration edges also start deferred. Workers cannot approve
proposals. Under b-only, the exploration conductor decides proposals not
claimed by a human with a separate selected, deferred or rejected decision
and reason, rather than waiting for human approval. Human choices take
precedence. Traversal requires selection of every proposal in the chain
by a human or, only under b-only, by the conductor.

Optional experiment outcome (success, negative, blocked or partial) is
separate from job status. Blocked and partial require reason and checkpoint.
Missing outcome means unknown. B should repair prerequisites before retrying,
not repeat blocked requests unchanged.

Reports can include skills mapping names to rules, build identifiers,
paired samples and assessment per the result and measurement schemas.
Build parent matches the visit base. Revision matches the frozen candidate
for verification or the working baseline for work. Record distinct scope,
shape, mask, repeats and paired times in ms per sample. Only uninstrumented
replay supports a speed verdict. Gain and regression require evidence in
that direction. Recommendation requires passing precision and gain without
a replay regression. Negative, partial or blocked outcomes cannot recommend.
A measurement may identify specific applied or adapted inputs by job with
contributions. A verdict never publishes automatically.

Worker proposals may include origin and mechanism using the same vocabulary
as edge. The author stays unknown if omitted, even when the submitter is known.

Workers may register up to four artifacts by simple .md, .txt or .json
filenames under build/VISIT-JOB within the assigned visit. Use only
shareable evidence. The daemon freezes the UTF-8 text into attachments
(JSON string keyed by filename) on work completion. It refuses symlinks,
hard links, non-regular files, NUL bytes, missing files and files larger
than 8192 bytes. Replay does not reopen paths.

archive stores a compressed Git binary diff against the visit base and
removes only the detached visit worktree after a verified round trip.
Only idle, completed visits outside active exploration are eligible.
Ignored files, submodules, local commits, divergent staged snapshots
and non-reproducible files are
refused. Git file contents and executable bits are preserved, not staging
state, empty directories or timestamps. restore recreates the worktree.
Both return visit, digest, bytes and storage. Patches are content addressed
and retained across restores. The per-graph limit is 64 MiB of distinct
compressed patches, not Git objects, active worktrees or event history.

work starts a new chat in the visit worktree and waits for its first answer.
Concurrent workers share that directory; use disjoint files. verify takes a
snapshot of tracked and nonignored work after workers finish, then starts
a fresh read-only chat in another checkout. Only one standalone PASS line
with the exact commit id and no conflicting PASS or FAIL accepts the snapshot.
Verdicts and HMZ markers may follow or precede prose. They must start
unquoted top-level lines outside code blocks and inline code. A heading
or emphasized FAIL also prevents acceptance; formatted PASS never grants it.
JSON after a marker may span lines or use a JSON fence. Consecutive JSON
objects, multiple or conflicting records are
not accepted. The original reply is retained.
An explicit turn cancellation or a final standalone, unquoted notice
*Info: Operation cancelled by user* (also canceled, optional Info: and
final period, case insensitive) outside code refuses work or verify (400).
Record cancelled instead of failed for the job and its assignment. Keep
historical events unchanged.
Keep the original answer if present. Never accept a partial verdict,
report or question from such a turn. Reconciliation flags legacy cancelled
replies for inspection only, without replay or history edits.
Other replies reject it. Inspect status even on exit 0. publish advances the
graph branch only to that verified commit, rejecting stale bases. A rejected
visit can be worked on and verified again. Nothing is pushed.

pause blocks new visits, work, verification and publication without stopping
open turns. resume lifts it. show returns the compact visit, job and edge
overview. history returns all events in sequence. Answers are JSON objects.

observe and direct give a read-only observer or conductor chat a fresh
summary of visits, edges and jobs, and return chat, answer and result
(an empty object unless a command was executed). Only direct with --allow
can issue a graph action. It accepts one JSON reply with op and params
as for graph.OP without graph or idem. The CLI supplies GRAPH. A missing
or mismatched action is refused. The action is run after the turn.

run authorizes up to N sequential conductor actions (visit, edge, work,
verify, publish or pause), checking the graph between turns. Stops at
pause, done, a pending decision or the limit. Returns chat, answer,
result and steps. Restart with the chat ID to continue. No automatic
retry of failed external actions. Worker and verifier jobs can end their
turn with `HMZ_ASK: question` instead of an answer. This records a waiting
job and frees its resources. feedback chooses the route for new questions:
user waits for answer; b-first asks a fresh read-only conductor session,
falling back to user on failure or abstention. With b-only (default)
there is no human decision route. Grant simple permission requests
locally. For choices and open questions B must choose the best supported
course using relevant recorded evidence. On abstention, invalid response,
failure or a request for human input, record a local decision to choose
autonomously and verify missing evidence without inventing it.
These decisions do not authorize selection, publication or other graph
writes. Only one nonempty `HMZ_ANSWER: ` is accepted from a decision chat.
ABSTAIN with an explanation, including after HMZ_ANSWER:, is abstention.
Fallback and escalated decisions retain the reply and reason in history.
Use questions to inspect pending decisions, resolve to retry B (including
legacy blocked b-only questions under the same autonomous rules), answer
only for user questions. After a decision the next work or verify of
that visit receives the answer. A resolved b-only question leaves the job
and assignment ready for continuation, not waiting for human input.
Resolution does not restart ended exploration. A verifier decision requires verify next
on the same candidate, not a new snapshot. run can schedule that continuation.
recover marks an orphaned running job failed only after its chat is known
to have stopped; never retries it. show includes feedback and questions.

explore returns a run ID and status immediately. One exploration per graph
runs in the local daemon. Each turn can
propose an edge, decide an unclaimed edge, create a visit, queue work or
verification using the same agent specification, wait for change or finish.
An unambiguous wrapped wait or done with an empty value is treated as
wait or done, never as a write. An explicit blocked reason in done stops
planning as failed, not completed. String arguments are not inferred for writes.
New explorations count decisions, including invalid plans, not accepted
waits or superseded turns. Wait suspends B until relevant graph changes
or a deadline, not chat startup or usage events. Legacy runs retain their
original turn counts. The next turn after an invalid plan receives correction
without repeating the malformed action in the state summary.
After two consecutive invalid plans B retries in a fresh session without
resetting the failure count or step budget.
Five consecutive invalid plans stop planning; after outstanding assignments
drain the run ends failed and the console receives a failure notice.
An accepted plan resets the count. Superseded plans do not count as errors.
The first visit may be a root; subsequent autonomous visits require a
selected edge. Publication remains manual. Independent assignments may
overlap; pending decisions block only their visit. Outstanding assignments
drain before termination. Paused or blocked queued work waits for release.
While assignments drain, status reports draining with the intended final
status and any failure reason. Planning has stopped: steer and new explore
requests are refused, but resume and pending decisions remain available.
An interrupted daemon does not replay assignments. Inspect before restarting.

stop ends an active exploration, including while paused, draining or finalizing. It
discards outstanding plans, cancels queued assignments and lets started
jobs finish. Returns run and status draining; final status stopped.
It does not pause the graph or cancel unrelated jobs. An idle graph refuses stop.
With --force also request cancellation of this exploration's open planning,
decision, work and verification turns, including those still starting.
This may escalate a draining stop. Still wait for settlement before reporting
stopped. This is not an OS kill or a guarantee about external processes.

metrics and summary each read one graph status snapshot without starting
a model. Both return revision and run (latest run ID or empty string).
metrics returns records across the graph keyed by job: visit, status,
candidate, fingerprint, source (report or measurement), numeric metrics,
evidence, available protocol, outcome, skills, build, samples, assessment
and contributions. Omit jobs without a record. commands groups timed leases
by resolved grant with sample counts, median, nearest-rank p95 and maximum
wait_ms and held_ms across jobs. Omit historical records without timings.
Never combine measurements or infer verification from a worker report.
summary returns graph-wide job status counts (jobs), outcome counts
(outcomes), verified or published visit IDs mapped to commits (candidates),
and latest (run state, budgets, reason, errors, summary and checkpoint when
available, assignment status counts and per-assignment results with job,
visit, status, outcome, reason, checkpoint, finding or error when available).
origins and mechanisms count proposal provenance and kinds separately,
including unknowns. No run yields empty latest. Do not infer experiment failure from cancellation.

Decision, time and token limits stop new assignments, not already queued
or running work. After those assignments settle, status changes to
finalizing. B receives their results and the limit reason and may make
at most three additional calls to decide existing proposals under the
current policy or finish with a summary and checkpoint. New work, verify,
visit or edge requests are refused with budget feedback, never queued.
These calls count toward metered tokens but not decision steps. No new
exploration or steering during finalization. Final status is limit; stop
discards pending finalization. An unavailable requested meter fails closed.
Time and token limits are soft; in-flight calls, queued work and finalization
can overshoot. Status includes steps, limit (continuous or a decimal string),
elapsed_seconds, configured max_seconds and max_tokens, tokens when metered,
the reason for a budget or manual stop and, when applicable, finalization_calls,
summary, checkpoint and finalization_error.

status returns revision, paused, run, nodes, visits, edges, jobs, questions
and queue. Nodes group visits by name. steer records human guidance for
the active run and invalidates an outstanding plan. decide records selected,
deferred or rejected with a reason, overriding B for future traversal
without undoing existing visits. Both wake a waiting conductor.

# OPTIONS

*--force*
	Cancel the active exploration's turns in addition to stopping planning.

*-h*, *--help*
	Show help and exit.

*--agent* _AGENT_
	Graph agent. Defaults to the existing binding, otherwise copilot-rsi/gpt-6.1-sol.

*--visit* _VISIT_
	Restrict pause or resume to this visit and branches reached via its
	edges. Nested pauses remain independent. Does not abort running turns.

*--steps* _N_
	Positive decision budget for explore (default 100). For run,
	positive conductor turn limit, at most 100.

*--continuous*
	Explore without a decision cap until completion, stop, another
	limit or failure. Mutually exclusive with --steps.

*--max-seconds* _N_
	Positive elapsed seconds since exploration started, including pauses.

*--max-tokens* _N_
	Positive total reported tokens at turn boundaries for this run's
	conductor, decision, work and verification sessions. No estimates.

*--watch*
	Keep observing until interrupted; emit JSON lines on graph changes,
	reusing the chat, checking the revision every two seconds. After
	the initial summary only changed graph records go to the model.

*--after* _VISITS_
	Comma-separated required published visits, checked before checkout.

*--conductor* _AGENT_
	Decision agent. Defaults to the initiating conductor for run or direct,
	otherwise the job's agent.

*--cuda* _DIR_
	Absolute CUDA toolkit root with bin/nvcc and lib64/libcublas.so.
	Requires --gpu. Sets CUDA_HOME, prepends bin and lib64 and disables TF32.

*--gpu* _DEVICE_
	Comma-separated local NVIDIA indices or UUIDs, pinned by UUID.

*--devices* _REQUEST_
	auto (default), none (no leases, hide CUDA), on-demand (command
	leases), shared:gpu:any, exclusive:gpu:any, or a comma-separated
	list of shared:KIND:ID or exclusive:KIND:ID. KIND is gpu, xpu or remote.
	ID and optional slash-separated local subresources use ASCII letters,
	digits, dot, underscore and hyphen, starting with a letter or digit.
	Use gpu for configured NVIDIA indices or UUIDs. Only requested GPU UUIDs
	are CUDA-visible. xpu is a logical local device; subresources require
	explicit binding by the job. remote is a whole-machine alias shared
	across transports. Use consistent case-sensitive names. Overlapping
	entries in one request are invalid. This does not open connections.

*--vram* _MIB_
	Minimum free MiB on the GPU (default 0). Requires --gpu.

*--cpu* _COUNT_, *--ram* _MIB_
	Positive decimal CPU and RAM reservations per job (defaults 1 and 512).

*--python* _DIR_
	Absolute Python environment root with bin/python. Prepends bin to PATH.

*--chat* _CHAT_
	Continue the role's chat instead of creating one. Its agent is retained.

*--allow* _OP_
	Authorize one visit, edge, work, verify, publish, pause or resume.

*--inputs* _LIST_
	With --via, name up to eight comma-separated apply:JOB, adapt:JOB or
	reference:JOB entries (256 characters total). Each must refer to an
	earlier verified or rejected verification in this graph. Candidates
	must be distinct and different from base. Returns inputs as a JSON
	string array with job, visit, candidate and mode.

*--origin* _ROLE_
	Declared idea source (user, operator, B, worker or joint), independent
	of the decision maker. Omitted means unknown.

*--source-events* _LIST_
	Up to 16 unique earlier event numbers, comma-separated, 256 characters.

*--parent-jobs* _LIST_
	Up to 16 unique completed Job IDs with a report or measurement,
	comma-separated, 256 characters.

*--mechanism* _KIND_
	One of new, combination, tuning or measurement.

*--falsification* _TEST_
	Nonblank failure criterion up to 1024 characters.

*--from-job* _JOB_
	With --via, fork the immutable candidate of a verified or rejected
	verify job in this graph. Record from_job, base and shared (tip at
	creation). Neither verdict nor metrics transfer. Publication requires
	new verification, unchanged shared tip and fast-forward ancestry.

*--via* _EDGE_
	Record a traversal.

*--lock* _RESOURCE_
	Refuse concurrent work holding the same graph-wide resource.

*--json*, *--daemon* _NAME_, *--no-color*
	As in *hmz*(1).

# EXIT STATUS

As in *hmz*(1).

# ENVIRONMENT

As in *hmz*(1).

# FILES

Console memory, estimated totals, cursor and pending reports persist in
the local state directory under hmz/console/GRAPH.json (console.schema.json).
The optional errors array holds the last 20 console errors, oldest first:
at (Unix seconds), op (operation), run (last observed run ID or empty),
kind (error category) and message (original error text without redaction).

The graph branch holds shared code, docs/ and tools/. Detached worktrees
are kept in .hmz-graph-GRAPH beside REPO. History is kept under the
daemon's state directory.
For accounting, the console reads session-state/ID/events.jsonl under the
configured local Copilot home only for session IDs recorded in this graph's
chats. It does not enumerate sessions or persist their transcripts.

# EXAMPLES

	hmz graph init demo /tmp/example-research
	hmz graph visit demo baseline "Document the baseline"
	hmz graph work demo V1 claude/sonnet "Write docs/baseline.md"
	hmz graph verify demo V1 claude/sonnet "Check baseline accuracy"
	hmz graph publish demo V1
