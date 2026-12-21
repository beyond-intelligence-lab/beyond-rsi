"""Native context ownership is independent of token telemetry."""

import json
from unittest.mock import MagicMock, patch

import pytest

from hmz.runtime.graph_sessions import PlannerContext, converse, planner_turn


def test_planner_prepend_and_refresh_on_compaction_or_session_change() -> None:
    client = MagicMock()
    chats = client.chats
    chats.get.return_value.agent = "copilot-rsi/test"
    chats.get.return_value.permission = "read-only"
    chats.start.return_value.chat = "first"
    turn = chats.follow.return_value
    turn.done, turn.failed = True, ""
    turn.wait.return_value = "answer"
    chats.ask.return_value = turn
    context = PlannerContext()
    previous: dict[str, str] = {}
    meter = MagicMock()

    def send(revision: int, used: int, ident: str = "one", failures: int = 0) -> str:
        chats.get.return_value.said = {"sessions": [{"ident": ident}]}
        meter.read.return_value = {"context": {"used": used}, "compact": True}
        state = {
            "revision": revision,
            "run": {"status": "running", "guidance": [str(revision)]},
            "jobs": {"J1": {"status": "worked"}, "J2": {"status": str(revision)}},
            "queue": {},
            "visits": {},
            "nodes": {},
            "edges": {},
            "questions": {},
        }
        chats.ask.reset_mock()
        if failures:
            previous["op"] = "invalid"
        with patch("hmz.runtime.graph_sessions.ADAPTERS", {"Copilot": meter}):
            _, chat = planner_turn(
                client,
                "/repo",
                "copilot-rsi/test",
                "Current policy. ",
                previous,
                failures,
                context=context,
                prefix="Principles. ",
                state=state,
            )
        previous.update(chat=chat, op="wait")
        sent = chats.ask if chats.ask.called else chats.start
        return sent.call_args.args[1]

    first = send(1, 500)
    assert first.startswith("Principles. Current policy.")
    assert "J1" in first
    warm = send(2, 500)
    assert warm.startswith("Current policy.")
    delta = json.loads(warm.split("State:\n")[1])
    assert delta["since_revision"] == 1
    assert delta["jobs"] == {"J2": {"status": "2"}}
    assert delta["run"]["guidance"] == ["2"]
    for full in (send(3, 120), send(4, 200, "two", 1)):
        assert full.startswith("Principles.")
        assert "J1" in full
        assert "since_revision" not in full
    chats.start.return_value.chat = "replacement"
    assert send(5, 300, "two", 2).startswith("Principles.")
    assert send(6, 0, "two").startswith("Principles.")
    unmetered = send(7, 0, "two")
    assert unmetered.startswith("Current policy.")
    assert "J1" in unmetered


def test_graph_reports_the_provider_failure_instead_of_an_empty_reply() -> None:
    client = MagicMock()
    turn = client.chats.follow.return_value
    turn.done, turn.failed, turn.ended = False, "", ("failed", "ModelUnavailable")
    turn.wait.return_value = None
    with pytest.raises(ValueError, match="ModelUnavailable"):
        converse(client, "/repo", "codex/unavailable", "hello")


def test_resume_refuses_a_chat_whose_model_changed() -> None:
    client = MagicMock()
    client.chats.get.return_value.agent = "codex/other"
    with pytest.raises(ValueError, match="bound to"):
        converse(client, "/repo", "codex/original", "next", "chat")
    client.chats.ask.assert_not_called()


@pytest.mark.parametrize("agent", ["codex/test", "copilot-rsi/test"])
def test_resume_refuses_a_writable_planner_chat(agent: str) -> None:
    client = MagicMock()
    saved = client.chats.get.return_value
    saved.agent, saved.permission = agent, "workspace-write"
    with pytest.raises(ValueError, match="read-only"):
        converse(client, "/repo", agent, "next", "chat")
    client.chats.ask.assert_not_called()


def test_planner_replaces_the_rejected_native_session_only_after_correction() -> None:
    client = MagicMock()
    chats = client.chats
    chats.get.return_value.agent = "copilot-rsi/test"
    chats.get.return_value.permission = "read-only"
    chats.start.return_value.chat = "fresh"
    turn = chats.follow.return_value
    turn.done, turn.failed = True, ""
    turn.wait.return_value = "answer"
    chats.ask.return_value = turn
    previous = {"op": "invalid", "chat": "old"}
    for failures, expected in [(1, "old"), (2, "fresh"), (3, "fresh")]:
        _, chat = planner_turn(
            client, "/repo", "copilot-rsi/test", "corrected goal", previous, failures
        )
        assert chat == expected
        previous["chat"] = chat
    chats.rest.assert_called_once_with("old")
    chats.start.assert_called_once_with(
        "/repo",
        "corrected goal",
        agent="copilot-rsi/test",
        permission="read-only",
        remember=False,
    )


def test_stream_reports_only_foreground_text_and_tools() -> None:
    client = MagicMock()
    client.chats.get.return_value.agent = "copilot/test"
    client.chats.get.return_value.permission = "read-only"
    turn = client.chats.ask.return_value
    turn.done, turn.failed, turn.answer = True, "", "final"
    turn.__iter__.return_value = [
        {"type": "event", "kind": "reasoning", "text": "private"},
        {"type": "event", "kind": "text", "whose": "child", "text": "nested"},
        {"type": "event", "kind": "tool", "text": "Read docs"},
        {"type": "event", "kind": "text", "text": "part"},
        {"type": "event", "kind": "result", "text": "final"},
    ]
    progress = MagicMock()
    with patch(
        "hmz.coganchor.agents.acp.GRAPH_STREAM", "Graph console A. Stream reply text. "
    ):
        answer = converse(
            client,
            "/repo",
            "copilot/test",
            "Graph console A. hello",
            "chat",
            progress=progress,
        )
    assert answer == ("final", "chat")
    assert [call.args for call in progress.call_args_list] == [
        ("tool", "Read docs"),
        ("text", "part"),
    ]


@pytest.mark.parametrize("agent", ["copilot-rsi/gpt-6.1-sol", "codex/gpt-5"])
def test_unmetered_chat_is_reused(agent: str) -> None:
    client = MagicMock()
    chats = client.chats
    chats.get.return_value.agent = agent
    chats.get.return_value.permission = "read-only"
    chats.start.return_value.chat = "original"
    turn = chats.follow.return_value
    turn.done, turn.failed = True, ""
    turn.wait.return_value = "answer"
    chats.ask.return_value = turn
    _, chat = converse(client, "/repo", agent, "first")
    assert converse(client, "/repo", agent, "next", chat) == ("answer", "original")
    chats.ask.assert_called_once_with("original", "next")
    chats.rest.assert_not_called()
