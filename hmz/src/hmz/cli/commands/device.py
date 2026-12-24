"""Use the device lease of the current graph job."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from hmz.cli.tree import Arg, Command, Example, Field, Unread

if TYPE_CHECKING:
    from hmz.cli.tree import Call
    from hmz.sdk.client import Client


def _device(call: Call) -> int:
    from hmz.reach import Route, dial
    from hmz.sdk import Refused
    from hmz.sdk.client import Client

    token = os.environ.get("HMZ_DEVICE_TOKEN")
    address = os.environ.get("HMZ_DEVICE_SOCKET")
    if not token or not address or call.daemon not in ("", "local"):
        raise Refused("Device commands require the local daemon inside a graph job.")
    with Client.over(dial(Route("unix", path=address)), kind="cli") as client:
        return _execute(call, client, token)


def _execute(call: Call, client: Client, token: str) -> int:
    from hmz.sdk import Refused

    if call.path[-1] == "status":
        context = client.graphs.device(token, "status")
        call.answers(context, [json.dumps(context)])
        return 0
    if not call.argv:
        raise Unread("Expected a foreground command after --.")
    context = client.graphs.device(token, "acquire", devices=call.devices)
    try:
        revision = context.get("guidance_revision")
        if revision and revision != context.get("guidance_read"):
            print(
                f"Graph guidance {revision} available. Check hmz device status in the parent job.",
                file=sys.stderr,
            )
        env = os.environ.copy()
        env.pop("HMZ_DEVICE_TOKEN", None)
        env.pop("HMZ_DEVICE_SOCKET", None)
        env["HMZ_DEVICE_CONTEXT"] = json.dumps(context)
        env["CUDA_VISIBLE_DEVICES"] = ",".join(
            dict.fromkeys(
                name.split("/", 1)[0]
                for entry in context["devices"].split(",")
                for _, kind, name in [entry.split(":", 2)]
                if kind == "gpu"
            )
        )
        try:
            status = subprocess.run(
                call.argv,
                env=env,
                check=False,
                stdout=sys.stderr if call.json else None,
            ).returncode
        except OSError as error:
            raise Refused(str(error)) from error
        code = status if status >= 0 else 128 - status
    except BaseException:
        client.graphs.device(token, "release")
        raise
    else:
        client.graphs.device(token, "release", exit_code=code)
    call.answers({"devices": context["devices"], "exit_code": code})
    return code


COMMANDS = (
    Command(
        "device",
        "use the current graph job's device allocation",
        commands=(
            Command(
                "status",
                "inspect the job's device allocation",
                run=_device,
                methods=("graph.device",),
                examples=(Example("hmz device status", "show the job allocation"),),
                prints="the job context as JSON",
                output=tuple(
                    Field(name, "string", label)
                    for name, label in (
                        ("graph", "graph name"),
                        ("job", "job identifier"),
                        ("devices", "job allocation"),
                        ("gpu_allowlist", "configured GPU UUIDs"),
                        ("guidance_revision", "latest steer event number"),
                        ("guidance_read", "last polled event number"),
                        ("guidance", "latest guidance for this run"),
                        ("guidance_truncated", "true for a clipped update"),
                    )
                ),
            ),
            Command(
                "run",
                "run a foreground command with device leases",
                run=_device,
                methods=("graph.device",),
                args=(
                    Arg(
                        ("--devices",),
                        "shared or exclusive devices",
                        "REQUEST",
                        required=True,
                    ),
                    Arg(("argv",), "command and arguments after --", many=True),
                ),
                examples=(
                    Example(
                        "hmz device run --devices shared:gpu:any -- ./accuracy",
                        "check accuracy on one configured GPU",
                    ),
                ),
                prints="the foreground command's output",
                output=(
                    Field("devices", "string", "resolved leases"),
                    Field("exit_code", "integer", "command exit status"),
                ),
            ),
        ),
    ),
)
