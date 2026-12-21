"""Local command leases live no longer than the connection or its graph job."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from hmz.rpc import PROTOCOL, Code, Dispatcher, Peer, RpcError, admit
from hmz.rpc.pipe import SocketPipe
from hmz.runtime.graph_pool import (
    CapacityError,
    DeviceBusyError,
    Pool,
    describe,
    devices,
    pool,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from hmz.rpc import Call
    from hmz.runtime.graph import Event, Fields


def _hello(call: Call) -> Event:
    from hmz.daemon.carrying import RELEASE

    admit(call.params["protocol"])
    if call.params["client"].get("kind") != "cli":
        raise RpcError(Code.REFUSED, "Expected a device CLI.")
    return {
        "version": RELEASE,
        "protocol": PROTOCOL,
        "machine": socket.gethostname().split(".")[0],
        "wsl": os.environ.get("WSL_DISTRO_NAME") or None,
        "newer": "",
        "device": "local",
    }


@dataclass
class Job:
    context: Fields
    spec: Fields
    commands: Pool
    records: list[Event]
    started: float = field(default_factory=time.monotonic)
    waiting: dict[str, tuple[str, float]] = field(
        default_factory=dict[str, tuple[str, float]]
    )
    held: dict[str, tuple[str, float]] = field(
        default_factory=dict[str, tuple[str, float]]
    )
    sequence: int = 0

    def leases(self, now: float) -> list[Event]:
        result: list[Event] = []
        grant = self.context["devices"]
        if grant not in {"none", "on-demand"}:
            result.append(
                {
                    "devices": grant,
                    "state": "held",
                    "elapsed_seconds": int(now - self.started),
                }
            )
        for resolved, since in self.held.values():
            result.append(
                {
                    "devices": resolved,
                    "state": "held",
                    "elapsed_seconds": int(now - since),
                }
            )
        for slot, (request, since) in self.waiting.items():
            entry: Event = {
                "devices": request,
                "state": "waiting",
                "elapsed_seconds": int(now - since),
            }
            if reason := self.commands.blocker(slot, command=True):
                entry["waiting_for"] = reason
            result.append(entry)
        return result


class Commands:
    def __init__(self, changed: threading.Condition) -> None:
        self.changed = changed
        self.jobs: dict[str, Job] = {}
        self.active: dict[object, tuple[Job, str, str]] = {}

    def snapshot(self, graph: str, jobs: Event) -> None:
        """Attach ephemeral device state only to the returned status projection."""
        with self.changed:
            now = time.monotonic()
            for job in self.jobs.values():
                key = job.context["job"]
                if job.context["graph"] == graph and key in jobs:
                    jobs[key] = {**jobs[key], "device_leases": job.leases(now)}

    def bind(self, graph: str, job: Fields, spec: Fields) -> str:
        token = secrets.token_hex(32)
        context = {
            "graph": graph,
            "job": job["job"],
            "devices": job["devices"],
            "gpu_allowlist": spec.get("gpu", ""),
        }
        # Fixed leases already exclude other jobs, but commands within the
        # same job still have to arbitrate access to that grant.
        held = job["devices"]
        commands = pool if held == "on-demand" else Pool(grant=devices(spec, held))
        self.jobs[token] = Job(context, spec, commands, [])
        return token

    @contextlib.contextmanager
    def serve(self, slot: str, token: str) -> Generator[None]:
        if not token:
            yield
            return
        dispatcher = Dispatcher()

        def device(call: Call) -> Fields:
            if call.params["token"] != token:
                raise RpcError(Code.REFUSED, "Wrong job.")
            try:
                return self.handle(call)
            except (ValueError, OSError) as error:
                raise RpcError(Code.REFUSED, str(error)) from error

        dispatcher.register("session.hello", _hello)
        dispatcher.register("graph.device", device)
        with (
            tempfile.TemporaryDirectory(prefix="hmz.") as folder,
            socket.socket(socket.AF_UNIX) as listener,
        ):
            address = str(Path(folder) / "device.sock")
            listener.bind(address)
            listener.listen()
            listener.settimeout(0.2)
            pool.bind(slot, self.jobs[token].context, token, address)
            peers: list[Peer] = []
            done = threading.Event()

            def listen() -> None:
                while not done.is_set():
                    try:
                        conn, _ = listener.accept()
                    except TimeoutError:
                        continue
                    peers[:] = [p for p in peers if not p.closed]
                    peers.append(Peer(SocketPipe(conn, trusted=True), dispatcher))

            thread = threading.Thread(target=listen, daemon=True)
            thread.start()
            try:
                yield
            finally:
                done.set()
                thread.join()
                for peer in peers:
                    peer.close()

    def end(self, token: str) -> Fields:
        with self.changed:
            job = self.jobs.pop(token, None)
            if not job:
                return {}
            for peer, (parent, _, _) in list(self.active.items()):
                if parent is job:
                    self.release(peer)
            self.changed.notify_all()
            return {"commands": json.dumps(job.records)} if job.records else {}

    def release(self, peer: object, exit_code: int | None = None) -> None:
        with self.changed:
            if active := self.active.pop(peer, None):
                job, slot, resolved = active
                job.commands.release(slot)
                job.held.pop(slot, None)
                job.records.append(
                    {
                        "devices": resolved,
                        "exit_code": exit_code
                        if exit_code is not None
                        else "interrupted",
                    }
                )
                self.changed.notify_all()

    def handle(self, call: Call) -> Fields:
        token, op = call.params["token"], call.params["op"]
        with self.changed:
            job = self.jobs.get(token)
            if not job:
                raise ValueError("No active device context.")
            if op == "status":
                return job.context
            if op == "release":
                if call.peer not in self.active or self.active[call.peer][0] is not job:
                    raise ValueError("No command on this connection.")
                self.release(call.peer, call.params.get("exit_code"))
                return job.context
            request = call.params.get("devices", "")
            if op != "acquire" or request in {"auto", "none", "on-demand"}:
                raise ValueError("Specify shared or exclusive devices.")
            claims = devices(job.spec, request)
            job.sequence += 1
            slot = f"{job.context['graph']}/{job.context['job']}/C{job.sequence}"
            spec = job.spec
            job.commands.enqueue(slot, claims, spec, command=True)
            job.waiting[slot] = (request, time.monotonic())
            try:
                while True:
                    if call.cancelled.is_set() or call.peer.closed:
                        raise RpcError(Code.CANCELLED, "Device request cancelled.")
                    if token not in self.jobs or call.peer in self.active:
                        raise ValueError(
                            "Job ended or connection already has a command."
                        )
                    try:
                        claims = job.commands.acquire(
                            slot, spec, claims, owner=slot, command=True
                        )
                    except DeviceBusyError:
                        # Unrelated graph events also notify this condition. Retry
                        # admission only when the conflict clears or the call ends.
                        self.changed.wait_for(
                            lambda: (
                                call.cancelled.is_set()
                                or call.peer.closed
                                or token not in self.jobs
                                or not job.commands.blocker(slot, command=True)
                            ),
                            timeout=1,
                        )
                        continue
                    except CapacityError:
                        # External memory pressure can change without a notification.
                        self.changed.wait_for(
                            lambda: (
                                call.cancelled.is_set()
                                or call.peer.closed
                                or token not in self.jobs
                            ),
                            timeout=2,
                        )
                        continue
                    resolved = describe(claims)
                    if job.context["devices"] == "on-demand":
                        job.held[slot] = (resolved, time.monotonic())
                    self.active[call.peer] = job, slot, resolved
                    call.peer.closing(lambda: self.release(call.peer))
                    return {**job.context, "devices": resolved}
            finally:
                job.waiting.pop(slot, None)
                job.commands.withdraw(slot)
                self.changed.notify_all()
