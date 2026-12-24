hmz-device(1)

# NAME

hmz-device - use the current graph job's device allocation

# SYNOPSIS

*hmz device status*

*hmz device run* *--devices* _REQUEST_ *--* _COMMAND_ [_ARG_...]

# DESCRIPTION

status prints the local daemon's JSON job context (graph, job, devices,
gpu_allowlist). run executes argv directly here with inherited streams,
HMZ_DEVICE_CONTEXT updated, no job token and CUDA limited to resolved
GPUs. Only foreground commands are supported. A job lease is reused
without upgrading it. For on-demand jobs wait for admission, release on
exit, disconnect or job end. Advisory only; external policies still apply.
With --json, run directs child stdout to stderr and prints one JSON
document with exit_code and devices.

In assigned device jobs, status also returns the latest guidance_revision
and guidance from steer in this graph and run when available. The revision
is the decimal event sequence. The message is capped at 4096 characters
with guidance_truncated set to "true" when clipped. Poll between commands.
A poll records the revision read, never adoption. run passes only the revision
to the command and warns on stderr of unpolled updates. Steering does not
cancel, rewrite or downgrade a command. Review the update in the parent job.

# OPTIONS

*-h*, *--help*
	Show help.

*--json*, *--daemon* _NAME_, *--no-color*
	See hmz(1). Only the local daemon may be used.

*--devices* _REQUEST_
	Explicit shared or exclusive devices as in hmz-graph(1), including
	a single gpu:any. No auto, none or on-demand here.

# EXIT STATUS

Child exit status (128 plus signal if signalled), 0 for status, otherwise
the standard hmz(1) errors.

# ENVIRONMENT

HMZ_DEVICE_TOKEN identifies the job on its local HMZ_DEVICE_SOCKET.
This dedicated Unix connection serves session.hello and graph.device
for the owning job, not the general daemon API. See hmz(1).

# FILES

None.

# EXAMPLES

	hmz device run --devices shared:gpu:any -- ./accuracy
	hmz device run --devices exclusive:remote:lab -- ./measure
