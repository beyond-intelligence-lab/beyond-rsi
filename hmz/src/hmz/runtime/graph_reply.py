"""Read graph records from top-level prose, not quoted examples or code."""

from __future__ import annotations

import json
import re
from functools import cache
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterator

    from markdown_it import MarkdownIt
    from markdown_it.rules_inline import StateInline

# Prompts, validation and replay must use the same record names.
_PREFIX = "HMZ_"
_KINDS = ("ASK", "ANSWER", "RESULT", "MEASURE")
ASK, ANSWER, RESULT, MEASURE = (_PREFIX + kind for kind in _KINDS)
_MARKER = re.compile(rf"^{_PREFIX}({'|'.join(_KINDS)}):[ \t]*")
_VERDICT = re.compile(r"^(?:PASS|FAIL)\b")
_FORMATTED_FAIL = re.compile(r"^(?:#{1,6}\s+)?[*_]{0,3}FAIL(?:\b|_)")
_ABSTAIN = re.compile(r"^ABSTAIN\b", re.IGNORECASE)
_CANCELLED = re.compile(r"(?:Info:\s*)?Operation cancell?ed by user\.?", re.IGNORECASE)
_FENCE = re.compile(r"(`{3,}|~{3,})(?:json)?[ \t]*", re.IGNORECASE)


class Reply(NamedTuple):
    """Decisions and evidence extracted from the same Markdown blocks."""

    verdicts: list[str]
    kind: str = ""
    payload: str = ""


@cache
def _markdown() -> MarkdownIt:
    from markdown_it import MarkdownIt
    from markdown_it.rules_inline import backtick

    def code_span(state: StateInline, silent: bool) -> bool:  # noqa: FBT001 - markdown-it callback
        # CommonMark folds newlines inside inline code to spaces. Keep the source range.
        start = state.pos
        count = len(state.tokens)
        matched = backtick(state, silent)
        if matched and not silent and len(state.tokens) > count:
            breaks = state.src.count("\n", start, state.pos)
            if breaks:
                first = state.src.count("\n", 0, start) + 1
                state.tokens[-1].meta["continuations"] = range(first, first + breaks)
        return matched

    parser = MarkdownIt("commonmark")
    parser.inline.ruler.at("backticks", code_span)
    return parser


def _lines(lines: list[str]) -> Iterator[tuple[int, str]]:
    for block in _markdown().parse("\n".join(lines)):
        if block.type == "inline" and block.level == 1 and block.map:
            hidden = {
                offset
                for child in block.children or []
                for offset in child.meta.get("continuations", ())
            }
            for offset, index in enumerate(range(*block.map)):
                if offset in hidden:
                    continue
                yield index, lines[index].strip()


class TurnCancelledError(ValueError):
    """A stopped turn is not a completed experiment."""


def check_completion(answer: str) -> None:
    """Some providers return a cancellation notice as a successful text result."""
    lines = answer.rstrip().splitlines()
    if (
        lines
        and _CANCELLED.fullmatch(lines[-1].strip())
        and any(index == len(lines) - 1 for index, _ in _lines(lines))
    ):
        raise TurnCancelledError(
            "Agent turn cancelled; partial output is not a completed job."
        )


def parse_reply(answer: str | Reply) -> Reply:
    """Read a reply once, including top-level lines styled as Setext headings."""
    if isinstance(answer, Reply):
        return answer
    check_completion(answer)
    lines = answer.splitlines()
    verdicts: list[str] = []
    marker: tuple[int, str, str] | None = None
    for index, line in _lines(lines):
        if _VERDICT.match(line) or _FORMATTED_FAIL.match(line):
            verdicts.append(line)
        match = _MARKER.match(line)
        if not match:
            continue
        if marker:
            if {marker[1], match[1]} == {"RESULT", "ASK"}:
                raise ValueError(
                    f"Expected one record. Conflicting {RESULT} and {ASK}. "
                    "Inspect the retained reply "
                    "without repeating work. Return only a report with reason and "
                    "checkpoint if blocked, or only a question if a decision is needed."
                )
            raise ValueError("Expected one question, answer, report or measurement.")
        kind, first = match[1], line[match.end() :]
        if kind in {"RESULT", "MEASURE"} and _FENCE.fullmatch(first):
            # Otherwise CommonMark treats the closing fence as an opener and hides later verdicts.
            lines[index : index + 1] = [line[: match.end()].rstrip(), first]
            return parse_reply("\n".join(lines))
        marker = index, kind, first
    if not marker:
        return Reply(verdicts)
    index, kind, first = marker
    body = "\n".join([first, *lines[index + 1 :]]).strip()
    if kind in {"ASK", "ANSWER"}:
        if not body or verdicts:
            raise ValueError("Expected one nonempty decision record without a verdict.")
        return Reply(verdicts, kind, body)
    return Reply(verdicts, kind, _json_payload(body))


def record(answer: str | Reply) -> tuple[str, str]:
    """Find one marker and retain its payload without surrounding commentary."""
    reply = parse_reply(answer)
    return reply.kind, reply.payload


def decision(answer: str) -> str:
    """Accept one explicit B decision, never an explained abstention."""
    kind, text = record(answer)
    if _ABSTAIN.match(answer.strip()) or (kind == "ANSWER" and _ABSTAIN.match(text)):
        raise ValueError("B abstained.")
    if kind != "ANSWER":
        raise ValueError(f"Expected one {ANSWER}: decision.")
    return text


def _json_payload(body: str) -> str:
    header, _, rest = body.partition("\n")
    fence = _FENCE.fullmatch(header)
    if fence:
        body = rest.lstrip()
    _, end = json.JSONDecoder(object_pairs_hook=unique_fields).raw_decode(body)
    tail = body[end:]
    if tail.partition("\n")[0].strip():
        raise ValueError("Expected one complete JSON report or measurement.")
    if fence:
        closing = re.match(rf"^\s*{fence[1]}[ \t]*(?:\n|$)", tail)
        if not closing:
            raise ValueError("Expected a closing JSON fence.")
        tail = tail[closing.end() :]
    if tail.lstrip().startswith("{"):
        raise ValueError("Expected only one JSON report or measurement.")
    return body[:end]


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject ambiguous objects before the decoder discards earlier keys."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON fields.")
    return fields
