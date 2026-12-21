"""Local research job capacity and per-runner environments."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from hmz.runtime.graph import Fields


def _inventory() -> list[tuple[str, str, str, str]]:
    result = subprocess.run(
        [
            "nvidia-smi",
            "--query-gpu=index,uuid,memory.free,driver_version",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if result.returncode:
        raise ValueError("NVIDIA GPU unavailable.")
    rows: list[tuple[str, str, str, str]] = []
    for line in result.stdout.splitlines():
        index, uuid, free, driver = (s.strip() for s in line.split(","))
        rows.append((index, uuid, free, driver))
    return rows


def _device(
    inventory: list[tuple[str, str, str, str]], device: str, minimum: int
) -> tuple[str, str]:
    visible = os.environ.get("CUDA_VISIBLE_DEVICES")
    for index, uuid, free, driver in inventory:
        if device not in {index, uuid}:
            continue
        if visible is not None and not {index, uuid}.intersection(visible.split(",")):
            raise ValueError("GPU outside daemon visibility.")
        if int(free) < minimum:
            raise CapacityError("Insufficient free GPU memory.")
        return uuid, driver
    raise ValueError("NVIDIA GPU unavailable.")


def _identity(root: str, relative: str) -> str:
    path = Path(root) / relative
    if not path.is_absolute() or os.pathsep in root or not path.is_file():
        raise ValueError(f"Expected absolute tool path: {path}")
    if relative.startswith("bin/") and not os.access(path, os.X_OK):
        raise ValueError(f"Tool is not executable: {path}")
    info = path.stat()
    return f"{path.resolve()}:{info.st_size}:{info.st_mtime_ns}"


def profile(params: Fields, *, active: set[str] | None = None) -> Fields:
    """Resolve a resource request to a repeatable toolchain and physical GPU."""
    spec = {k: params.get(k, "") for k in ("cuda", "python", "gpu")}
    for key, default in (("cpu", "1"), ("ram", "512"), ("vram", "0")):
        value = params.get(key, default)
        if not value.isdecimal() or (key != "vram" and not int(value)):
            raise ValueError(f"Invalid {key} reservation.")
        spec[key] = str(int(value))
    if spec["gpu"]:
        devices: dict[str, str] = {}
        inventory = _inventory() if active is None or active else []
        for index, name in enumerate(spec["gpu"].split(",")):
            if active is not None and name not in active:
                uuid, driver = name, params["driver"].split(",")[index]
            else:
                uuid, driver = _device(inventory, name, int(spec["vram"]))
            if uuid in devices:
                raise ValueError("Duplicate GPU.")
            devices[uuid] = driver
        spec["gpu"] = ",".join(devices)
        spec["driver"] = ",".join(devices.values())
    elif spec["cuda"] or int(spec["vram"]):
        raise ValueError("CUDA and VRAM need a GPU.")
    if spec["python"]:
        spec["interpreter"] = _identity(spec["python"], "bin/python")
    if spec["cuda"]:
        spec["compiler"] = _identity(spec["cuda"], "bin/nvcc")
        spec["cublas"] = _identity(spec["cuda"], "lib64/libcublas.so")
    spec["fingerprint"] = hashlib.sha256(
        json.dumps(spec, sort_keys=True).encode()
    ).hexdigest()
    return spec


def environment(spec: Fields) -> Fields:
    """Prepare overrides for one fresh local runner, never the parent process."""
    env = {"CUDA_VISIBLE_DEVICES": spec["gpu"], "OMP_NUM_THREADS": spec["cpu"]}
    paths: list[str] = []
    if python := spec["python"]:
        paths.append(f"{python}/bin")
        env["VIRTUAL_ENV"] = python
    if cuda := spec["cuda"]:
        paths.append(f"{cuda}/bin")
        env.update(
            CUDA_HOME=cuda,
            NVIDIA_TF32_OVERRIDE="0",
            LD_LIBRARY_PATH=os.pathsep.join(
                filter(None, [f"{cuda}/lib64", os.environ.get("LD_LIBRARY_PATH")])
            ),
        )
    if paths:
        env["PATH"] = os.pathsep.join([*paths, os.environ.get("PATH", os.defpath)])
    return env


def _overlap(left: str, right: str) -> bool:
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def devices(spec: Fields, request: str) -> Fields:
    """Canonical resource -> mode. Numeric NVIDIA aliases never become lock keys."""
    allowed = spec.get("gpu", "").split(",") if spec.get("gpu") else []
    if request == "auto":
        return {f"gpu:{uuid}": "exclusive" for uuid in allowed}
    if request in {"none", "on-demand"}:
        return {}
    if allowed and request in {"shared:gpu:any", "exclusive:gpu:any"}:
        return {"gpu:any": request.partition(":")[0]}
    claims: Fields = {}
    inventory = None
    for entry in request.split(","):
        mode, _, resource = entry.partition(":")
        kind, _, path = resource.partition(":")
        name, slash, suffix = path.partition("/")
        if (
            mode not in {"shared", "exclusive"}
            or kind not in {"gpu", "xpu", "remote"}
            or (kind == "remote" and slash)
            or not all(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", s) for s in path.split("/")
            )
        ):
            raise ValueError("Expected shared:KIND:ID or exclusive:KIND:ID.")
        if kind == "gpu":
            if allowed and name.isdecimal():
                if inventory is None:
                    inventory = _inventory()
                name, _ = _device(inventory, name, 0)
            if name not in allowed:
                raise ValueError("GPU outside graph profile.")
            resource = f"gpu:{name}{slash}{suffix}"
        if any(_overlap(resource, held) for held in claims):
            raise ValueError("Overlapping device requests.")
        claims[resource] = mode
    return claims


def describe(claims: Fields) -> str:
    """Render the effective request for replay, including canonical UUIDs."""
    return ",".join(f"{mode}:{name}" for name, mode in claims.items()) or "none"


def _conflict(request: Fields, other: Fields) -> str:
    for name, mode in request.items():
        for held, access in other.items():
            if _overlap(name, held) and "exclusive" in {mode, access}:
                return held
    return ""


class Pool:
    """Atomically reserve resources across graphs served by this daemon."""

    def __init__(self, *, grant: Fields | None = None) -> None:
        self._grant = grant
        self._held: dict[str, Fields] = {}
        self._leases: dict[str, tuple[str, Fields]] = {}
        self._waiting: dict[str, Fields] = {}
        self._flexible: set[str] = set()
        self._pending_hosts: dict[str, Fields] = {}
        self._contexts: dict[str, Fields] = {}
        self._lock = threading.Lock()

    def _allowed(self, resource: str, mode: str) -> bool:
        if self._grant is None:
            return True
        return any(
            (resource == name or resource.startswith(name + "/"))
            and access in {mode, "exclusive"}
            for name, access in self._grant.items()
        )

    def _candidates(self, spec: Fields, mode: str) -> Fields:
        candidates = {
            f"gpu:{gpu}": mode
            for gpu in spec.get("gpu", "").split(",")
            if gpu and self._allowed(f"gpu:{gpu}", mode)
        }
        if not candidates:
            raise ValueError("No eligible GPU in profile or job lease.")
        return candidates

    def enqueue(
        self,
        owner: str,
        claims: Fields,
        spec: Fields | None = None,
        *,
        command: bool = False,
    ) -> None:
        """Preserve arrival order across retries, including waiting writers."""
        with self._lock:
            if "gpu:any" in claims:
                claims = self._candidates(spec or {}, claims["gpu:any"])
                self._flexible.add(owner)
            if spec and not command:
                self._pending_hosts[owner] = spec
            self._waiting[owner] = claims

    def withdraw(self, owner: str) -> None:
        with self._lock:
            self._waiting.pop(owner, None)
            self._flexible.discard(owner)
            self._pending_hosts.pop(owner, None)

    def _blocker(self, owner: str, claims: Fields, *, command: bool = False) -> str:
        for holder, other in self._leases.values():
            if device := _conflict(claims, other):
                return f"{device} held by {holder}"
        for earlier, other in self._waiting.items():
            if earlier == owner:
                break
            if device := _conflict(claims, other):
                # A command already holds its parent's CPU/RAM. Waiting behind
                # a job that needs those same cores would deadlock both.
                if command and earlier in self._pending_hosts:
                    try:
                        self._capacity(self._pending_hosts[earlier])
                    except CapacityError:
                        continue
                return f"{device} reserved for earlier {earlier}"
        return ""

    def blocker(self, owner: str, *, command: bool = False) -> str:
        with self._lock:
            claims = self._waiting.get(owner, {})
            if owner in self._flexible:
                return min(
                    (
                        self._blocker(owner, {k: v}, command=command)
                        for k, v in claims.items()
                    ),
                    key=len,
                )
            return self._blocker(owner, claims, command=command)

    def acquire(
        self,
        slot: str,
        spec: Fields,
        claims: Fields | None = None,
        *,
        owner: str = "",
        command: bool = False,
    ) -> Fields:
        """Admit all resources or none. Hardware queries never block host lookups."""
        if claims is None:
            claims = devices(spec, "auto")
        if "gpu:any" in claims:
            with self._lock:
                candidates = sorted(
                    self._candidates(spec, claims["gpu:any"]),
                    key=lambda gpu: sum(
                        any(_overlap(gpu, name) for name in held)
                        for _, held in self._leases.values()
                    ),
                )
            errors: list[ValueError] = []
            for gpu in candidates:
                try:
                    return self.acquire(
                        slot,
                        spec,
                        {gpu: claims["gpu:any"]},
                        owner=owner,
                        command=command,
                    )
                except ValueError as error:
                    errors.append(error)
            # A lease-free candidate makes blocker() clear even when that
            # GPU is short of memory. Use the timed capacity retry in that case.
            for kind in (CapacityError, DeviceBusyError):
                for error in errors:
                    if isinstance(error, kind):
                        raise error
            raise errors[0]
        if (not claims and self._grant is not None) or any(
            not self._allowed(name, mode) for name, mode in claims.items()
        ):
            raise ValueError("Command outside job lease.")
        gpus = dict.fromkeys(
            name[4:].partition("/")[0] for name in claims if name.startswith("gpu:")
        )
        with self._lock:
            if reason := self._blocker(owner, claims, command=command):
                raise DeviceBusyError(reason)
        if self._grant is None and spec and profile(spec, active=set(gpus)) != spec:
            raise ValueError("Graph hardware or toolchain changed.")
        with self._lock:
            if reason := self._blocker(owner, claims, command=command):
                raise DeviceBusyError(reason)
            if spec and not command:
                self._capacity(spec)
            self._waiting.pop(owner, None)
            self._flexible.discard(owner)
            self._pending_hosts.pop(owner, None)
            self._leases[slot] = (owner or slot, claims)
            if not command:
                self._held[slot] = {**spec, "gpu": ",".join(gpus)}
            return claims

    def bind(self, slot: str, context: Fields, token: str, address: str) -> None:
        with self._lock:
            self._contexts[slot] = {
                "HMZ_DEVICE_CONTEXT": json.dumps(context),
                "HMZ_DEVICE_TOKEN": token,
                "HMZ_DEVICE_SOCKET": address,
            }

    def host_blocker(self, spec: Fields) -> str:
        """Check one more job's CPU and RAM without reserving a slot."""
        if spec:
            with self._lock:
                try:
                    self._capacity(spec)
                except ValueError as error:
                    return str(error)
        return ""

    def _capacity(self, spec: Fields) -> None:
        held = self._held.values()
        cores = os.process_cpu_count() or 1
        if int(spec["cpu"]) > cores:
            raise ValueError("CPU request exceeds host capacity.")
        if int(spec["cpu"]) + sum(int(item.get("cpu", 0)) for item in held) > cores:
            raise CapacityError("Insufficient CPU capacity.")
        memory = psutil.virtual_memory()
        requested = int(spec["ram"]) << 20
        if requested > memory.total:
            raise ValueError("RAM request exceeds host capacity.")
        if (
            requested > memory.available
            or requested + sum(int(item.get("ram", 0)) << 20 for item in held)
            > memory.total
        ):
            raise CapacityError("Insufficient RAM.")

    def release(self, slot: str) -> None:
        """Return all resources for one completed job."""
        with self._lock:
            self._held.pop(slot, None)
            self._contexts.pop(slot, None)
            self._leases.pop(slot, None)

    def overrides(self, slot: str) -> Fields | None:
        """Look up a newly allocated chat slot, leaving ordinary hosts untouched."""
        with self._lock:
            spec = self._held.get(slot)
            if spec is None:
                return None
            env = environment(spec) if "cpu" in spec else {"CUDA_VISIBLE_DEVICES": ""}
            if slot in self._contexts:
                env.update(self._contexts[slot])
                env["PATH"] = os.pathsep.join(
                    [
                        env.get("PATH", os.environ.get("PATH", os.defpath)),
                        str(Path(sys.executable).parent),
                    ]
                )
            return env


class CapacityError(ValueError):
    """Host capacity is temporarily occupied; no worker has started."""


class DeviceBusyError(ValueError):
    """A conflicting lease or earlier waiter prevents admission."""

    def __init__(self, reason: str) -> None:
        label = "GPU" if reason.startswith("gpu:") else "Device"
        super().__init__(f"{label} busy. {reason}")


pool = Pool()
runner_env: ContextVar[dict[str, str] | None] = ContextVar("runner_env", default=None)
