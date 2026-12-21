"""Native context ownership is independent of token telemetry."""

from unittest.mock import MagicMock, patch

import pytest

from hmz.runtime.graph_sessions import converse, planner_turn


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
