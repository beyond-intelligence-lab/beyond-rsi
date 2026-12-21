beyond(1)

# NAME

beyond - open a local research workspace with agent A

# SYNOPSIS

*beyond* [*--repo* _DIR_] [*--workspace* _DIR_] [*--agent* _AGENT_] [_TASK_]

*beyond* *--resume* [_GRAPH_] [*--agent* _AGENT_]

*beyond doctor*

*beyond --login-codex* _NAME_

*beyond --codex-account* [_NAME_]

*beyond daemon status*

*beyond daemon stop*

*beyond daemon restart*

# DESCRIPTION

Open the local hmz graph console. A new workspace initializes a graph
using graph init on a committed Git root or empty directory. An existing
workspace reopens its bound graph; an explicit conflicting repo is refused.
TASK is one initial console input. Console commands and confirmation rules
are those of hmz-graph(1). Exit with /quit or EOF.
Startup checks recorded replies for missed results without changing the
graph. Use /reconcile to inspect suggestions. A startup notice is not
a confirmation prompt and never replays work.
Interactive terminals show Markdown replies, live activity and status.
Ctrl+T toggles recent tool details at the prompt without submitting input.
Write confirmations are always visible. Live previews contain only reply
text, not reasoning or action parameters.

*doctor* alone checks the local daemon and runs a read-only sandbox
startup probe through its controller. Reports the daemon's preferred
bubblewrap path and version on Linux and the actual probe result.
Does not open a graph, change the last workspace or call a model.
Exit 1 if the probe fails. A running controller may predate PATH changes.

Account commands run alone and never open a graph or change the last
workspace. Account names start with an ASCII letter or digit followed by
ASCII letters, digits, dots, underscores or hyphens. The name local is
reserved for the machine's own login.

*daemon* as the first argument manages the local daemon without opening a
workspace, changing the last graph or calling a model. Use *--* before a
literal task named daemon. No workspace or resume options apply here.

*daemon status*
	Report stopped or the PID, mode, state, active explorations and graph
	job count without starting a daemon.

*daemon stop*
	Drain the local on-demand daemon and wait for it to release its endpoint.
	Stop planning across all graphs, cancel queued assignments and let started
	jobs finish and record results. Independent runners are left for adoption.
	Already stopped is success. No daemon is started and no signal is sent.
	A later client can start the daemon again.

*daemon restart*
	As *daemon stop*, then start the on-demand daemon with this installation
	and report its status after it answers. If stopped, just start it.
	Neither command resumes explorations. Both refuse to replace a foreground
	or service-managed *hmz daemon serve* or a daemon without lifecycle support.

# OPTIONS

*--repo* _DIR_
	Repository for a new workspace; defaults to the current directory.

*--workspace* _DIR_
	Directory containing .beyond.json, created if needed. Defaults to
	a separate local state directory per canonical repository path.

*--agent* _AGENT_
	Bind a new graph to a concrete agent (default copilot-rsi/gpt-6.1-sol).
	All reopen paths reuse its binding as in hmz-graph(1). A conflicting
	agent is refused before opening a chat or updating the last workspace.
	Not available with doctor.
	For a new graph only, codex/MODEL uses the Beyond Codex default;
	codex@NAME/MODEL selects a named account instead. Refuse an unknown or
	unusable named account before graph creation. Never substitute a new
	default when reopening an existing graph.

*--login-codex* _NAME_
	Use the SDK's Codex device sign-in for a named account, without
	replacing the machine's login or selecting a default. Exit 1 on failure.

*--codex-account* [_NAME_]
	Print the Beyond Codex default (initially local). With NAME, first
	set it to a usable named Codex account or local. This does not change
	the default agent for new graphs.

*--resume* [_GRAPH_]
	Open an existing local graph by name or the last graph opened by
	beyond. Never create a graph, unpause it or replay tasks. Exclusive
	with repo, workspace and task.

*-h*, *--help*
	Show help and exit.

# EXIT STATUS

0 on normal exit or help, 1 on startup or daemon management failure, 2 on usage error,
130 on keyboard interrupt.

# ENVIRONMENT

Uses the local HMZ environment and XDG state directory as in hmz(1).
On Linux a compatible bubblewrap (0.5 or later) beside the environment's
Python is preferred when starting a new local controller. Otherwise use
normal system discovery. Sandbox policy is never relaxed.

# FILES

The workspace binding .beyond.json and hmz/beyond/last.json under
local state follow beyond.schema.json. Default workspace directories
live under hmz/beyond/. Graph data and sessions remain in HMZ.
The Codex default in hmz/beyond/codex-account.json under local state
follows codex-account.schema.json and contains only an alias.
Daemon management uses the local socket and record of hmz-daemon(1).

# EXAMPLES

	beyond --repo ./repo --workspace ./experiment
	beyond --agent codex/gpt-5
	beyond --login-codex research
	beyond --codex-account research
	beyond --codex-account local
	beyond --resume
	beyond --resume strassen-rsi
	beyond daemon status
	beyond daemon restart
