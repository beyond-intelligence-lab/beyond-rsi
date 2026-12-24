"""Internal client for the graph methods in the daemon's OpenRPC document."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal

from hmz.rpc import Code
from hmz.sdk.families import Family

if TYPE_CHECKING:
    from collections.abc import Mapping


METHOD_NOT_FOUND = Code.METHOD_NOT_FOUND
CONFLICT = Code.CONFLICT


class Graphs(Family):
    """Graph operations and commands sharing a job's device connection."""

    METHODS: ClassVar = tuple(
        f"graph.{op}"
        for op in (
            "doctor",
            "device",
            "explore",
            "stop",
            "status",
            "steer",
            "decide",
            "init",
            "bind",
            "feedback",
            "questions",
            "answer",
            "resolve",
            "recover",
            "reconciliation",
            "reconcile",
            "configure",
            "show",
            "history",
            "visit",
            "edge",
            "work",
            "verify",
            "publish",
            "archive",
            "restore",
            "pause",
            "resume",
        )
    )

    def request(self, op: str, params: Mapping[str, Any]) -> dict[str, Any]:
        method = f"graph.{op}"
        if method not in self.METHODS:
            raise ValueError("Unknown graph operation.")
        return self._client.call(method, params)

    def device(
        self,
        token: str,
        op: Literal["status", "acquire", "release"],
        *,
        devices: str | None = None,
        exit_code: int | None = None,
    ) -> dict[str, str]:
        return self._call(
            "graph.device", token=token, op=op, devices=devices, exit_code=exit_code
        )
