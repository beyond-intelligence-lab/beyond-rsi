beyond(1)

# NAME

beyond - open a local research workspace with agent A

# SYNOPSIS

*beyond* [*--repo* _DIR_] [*--workspace* _DIR_] [*--agent* _AGENT_] [_TASK_]

*beyond* *--resume* [_GRAPH_] [*--agent* _AGENT_]

*beyond doctor*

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

*--resume* [_GRAPH_]
	Open an existing local graph by name or the last graph opened by
	beyond. Never create a graph, unpause it or replay tasks. Exclusive
	with repo, workspace and task.

*-h*, *--help*
	Show help and exit.

# EXIT STATUS

0 on normal exit or help, 1 on startup failure, 2 on usage error,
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

# EXAMPLES

	beyond --repo ./repo --workspace ./experiment
	beyond --agent codex/gpt-5
	beyond --resume
	beyond --resume strassen-rsi
