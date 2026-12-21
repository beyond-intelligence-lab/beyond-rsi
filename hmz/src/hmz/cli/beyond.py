"""Open a local research console without managing graph IDs by hand."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from hmz import atomic, places
from hmz.cli import graph_console
from hmz.cli.tree import Call
from hmz.model.accounts import name_refused
from hmz.model.graph import DEFAULT_AGENT
from hmz.rpc import Code
from hmz.sdk import Refused


def _default_account(home: Path) -> str:
    try:
        saved = json.loads((home / "codex-account.json").read_bytes())
    except FileNotFoundError:
        return "local"
    if (
        not isinstance(saved, dict)
        or saved.keys() != {"account"}
        or not isinstance(saved["account"], str)
        or name_refused(saved["account"])
    ):
        raise ValueError("Invalid Beyond Codex default account.")
    return saved["account"]


def _named(call: Call, name: str) -> None:
    if problem := name_refused(name):
        raise ValueError(problem)
    if name == "local":
        raise ValueError("local is reserved for the machine's own Codex login.")
    account = call.client.accounts.list().account("codex", name)
    if account is None or not account.usable:
        raise ValueError(
            f"Codex account {name!r} unavailable. Use beyond --login-codex {name}."
        )


def _login(name: str) -> int:
    from hmz.sdk.accounts import Accounts
    from hmz.sdk.families.accounts import Account

    if problem := name_refused(name):
        raise ValueError(problem)
    if name == "local":
        raise ValueError("Choose a named account, not local.")
    provider = Account(
        cli="codex",
        name=name,
        way="device",
        sets=(),
        made="",
        models=(),
        asked="",
        serves=(),
        usable=False,
    )
    return int(Accounts().sign_in(provider, "device") != 0)


def _new_agent(call: Call, home: Path) -> str:
    if call.agent is None:
        return DEFAULT_AGENT
    head, slash, model = call.agent.partition("/")
    cli, explicit, name = head.partition("@")
    if cli != "codex" or not slash:
        return call.agent
    if not explicit:
        name = _default_account(home)
        if name == "local":
            return call.agent
    _named(call, name)
    return f"codex@{name}/{model}"


def _read(path: Path) -> dict[str, str]:
    binding = json.loads(path.read_bytes())
    if (
        not isinstance(binding, dict)
        or binding.keys() != {"repo", "graph"}
        or not isinstance(binding["repo"], str)
        or not Path(binding["repo"]).is_absolute()
        or not isinstance(binding["graph"], str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", binding["graph"])
    ):
        raise ValueError(f"Invalid workspace binding: {path}")
    return {"repo": binding["repo"], "graph": binding["graph"]}


def _open(call: Call, home: Path) -> dict[str, str]:
    args = call.given
    if args.resume is not None:
        if args.resume:
            state = call.client.call("graph.show", {"graph": args.resume})
            return {"graph": args.resume, "repo": state["repo"]}
        if not (home / "last.json").exists():
            raise ValueError(
                "No recent workspace. Use beyond or beyond --resume GRAPH."
            )
        binding = _read(home / "last.json")
    else:
        repo = (args.repo or Path.cwd()).resolve()
        key = hashlib.sha256(bytes(repo)).hexdigest()[:20]
        workspace = args.workspace.resolve() if args.workspace else home / key
        marker = workspace / ".beyond.json"
        if not marker.exists() and not marker.is_symlink():
            agent = _new_agent(call, home)
            workspace.mkdir(parents=True, exist_ok=True)
            suffix = hashlib.sha256(bytes(workspace)).hexdigest()[:20]
            name = re.sub(r"[^A-Za-z0-9_-]", "-", repo.name)[:40] or "repo"
            binding = {"graph": f"{name}-{suffix}", "repo": str(repo)}
            call.client.call("graph.init", {**binding, "agent": agent})
            args.agent = agent
            atomic.creates(marker, json.dumps(binding), mode=0o600)
            return binding
        binding = _read(marker)
        if args.repo and binding["repo"] != str(repo):
            raise ValueError("Workspace belongs to another repository.")
    state = call.client.call("graph.show", {"graph": binding["graph"]})
    if state["repo"] != binding["repo"]:
        raise ValueError("Workspace does not match the local graph.")
    return binding


def _status(info: dict[str, Any]) -> None:
    graphs = ", ".join(info["graphs"]) or "none"
    print(
        f"beyond daemon: {info['state']} (pid {info['pid']}, {info['mode']}); "
        f"explorations: {graphs}; active graph jobs: {info['jobs']}",
        flush=True,
    )


def _daemon(argv: list[str]) -> int:
    from hmz import where
    from hmz.reach import dial
    from hmz.rpc import Closed
    from hmz.sdk.client import Client

    parser = argparse.ArgumentParser(prog="beyond daemon", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("status", help="inspect the local daemon without starting it")
    commands.add_parser(
        "stop", help="drain all local graphs and stop the on-demand daemon"
    )
    commands.add_parser("restart", help="drain and reload the on-demand daemon")
    action = parser.parse_args(argv).action
    try:
        pipe = dial("unix:")
    except (FileNotFoundError, ConnectionRefusedError):
        if action != "restart":
            print("beyond daemon: stopped")
            return 0
    else:
        with Client.over(pipe, kind="cli") as client:
            if action == "status":
                _status(client.hosts.daemon_status())
                return 0
            info = client.hosts.drain()
        _status(info)
        at = where.at()
        while where.held(at).get("pid") == info["pid"]:
            time.sleep(0.2)
        if action == "stop":
            print("beyond daemon: stopped")
            return 0
    try:
        replacement = Client.local(kind="cli")
    except OSError as error:
        # Retry a lost hello once, never the drain or a protocol refusal.
        if not isinstance(getattr(error.__cause__, "__cause__", None), Closed):
            raise
        replacement = Client.local(kind="cli")
    with replacement as client:
        ready = client.hosts.daemon_status()
    if ready["state"] != "running" or ready["mode"] != "on-demand":
        raise Refused("No replacement on-demand daemon is ready.")
    _status(ready)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Manage the local daemon or start A in a research workspace."""
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["daemon"]:
        try:
            return _daemon(argv[1:])
        except (OSError, Refused) as error:
            message = (
                "This daemon does not support lifecycle management. "
                "Finish active work and stop it through its original launcher."
                if isinstance(error, Refused) and error.code == Code.METHOD_NOT_FOUND
                else str(error)
            )
            print(f"beyond daemon: {message}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130
    parser = argparse.ArgumentParser(
        prog="beyond",
        description=__doc__,
        allow_abbrev=False,
        epilog="Manage the local daemon: beyond daemon {status,stop,restart}",
    )
    parser.add_argument(
        "--repo", type=Path, metavar="DIR", help="Git root (default: current directory)"
    )
    parser.add_argument(
        "--workspace", type=Path, metavar="DIR", help="research workspace directory"
    )
    parser.add_argument(
        "--agent",
        help="agent for a new graph (e.g. codex@research/gpt-6.2-sol); must match on resume",
    )
    accounts = parser.add_mutually_exclusive_group()
    accounts.add_argument(
        "--login-codex",
        metavar="NAME",
        help="sign in a separate Codex account by device code",
    )
    accounts.add_argument(
        "--codex-account",
        nargs="?",
        const="",
        metavar="NAME",
        help="show or set the Codex default for new graphs (local for machine login)",
    )
    parser.add_argument(
        "--resume",
        nargs="?",
        const="",
        metavar="GRAPH",
        help="reopen the last or named graph",
    )
    parser.add_argument(
        "task",
        nargs="?",
        help="initial message to A, or doctor to check sandbox startup",
    )
    args = parser.parse_args(argv)
    if (args.login_codex is not None or args.codex_account is not None) and any(
        x is not None
        for x in (args.repo, args.workspace, args.task, args.resume, args.agent)
    ):
        parser.error("account commands must be used alone")
    if args.resume is not None and any(
        x is not None for x in (args.repo, args.workspace, args.task)
    ):
        parser.error("--resume cannot be combined with --repo, --workspace or a task")
    doctor = args.task == "doctor" and not args.repo and not args.workspace
    if doctor and args.agent is not None:
        parser.error("doctor cannot be combined with --agent")
    call = Call(("graph", "console"), args)
    try:
        if args.login_codex is not None:
            return _login(args.login_codex)
        home = places.state() / "beyond"
        if args.codex_account is not None:
            if name := args.codex_account:
                if name != "local":
                    _named(call, name)
                home.mkdir(parents=True, exist_ok=True)
                atomic.writes(
                    home / "codex-account.json",
                    json.dumps({"account": name}),
                    mode=0o600,
                )
            print(_default_account(home))
            return 0
        if doctor:
            try:
                report = call.client.call("graph.doctor", {})
            except Refused as error:
                if error.code == Code.METHOD_NOT_FOUND:
                    raise ValueError(
                        "The running daemon predates doctor. Close idle HMZ clients "
                        "and retry after the daemon exits."
                    ) from error
                raise
            print("Local daemon: OK")
            if sys.platform.startswith("linux"):
                print(
                    f"Preferred bwrap: {report['bwrap'] or 'not found'} "
                    f"({report['version'] or 'unknown version'})"
                )
            if report["ok"]:
                print("Read-only sandbox: OK")
                return 0
            print(f"Read-only sandbox: FAILED. {report['diagnostic']}", file=sys.stderr)
            return 1
        binding = _open(call, home)
        args.graph = binding["graph"]
        console = graph_console.Console(call)
        status = console.rpc("status")
        home.mkdir(parents=True, exist_ok=True)
        atomic.writes(home / "last.json", json.dumps(binding), mode=0o600)
        mode = "paused" if status["paused"] else status["run"].get("status", "idle")
        console.emit(
            f"beyond | {console.repo} | {len(status['visits'])} visits | {mode}"
        )
        graph_console.interact(console, args.task)
    except (OSError, ValueError, Refused) as error:
        print(f"beyond: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        call.close()
    return 0
