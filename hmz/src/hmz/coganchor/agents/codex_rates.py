"""Public Standard-speed Codex rates, in integer nanocredits per token."""

from __future__ import annotations

import contextlib
import re
import threading
import time
from html.parser import HTMLParser
from http import HTTPStatus
from http.client import HTTPException, HTTPSConnection
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from hmz import atomic, places

_ARTICLE = "/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business"
_DAY = 86400
_MAX_BYTES = 2_000_000
_HEADER = ["Credits per 1M tokens", "Input", "Cached input", "Output"]
_MODEL = r"^gpt-[0-9][a-z0-9.-]*$"
_lock = threading.Lock()


class RateCard(BaseModel):
    """A failed check advances checked, never fetched or the last valid prices."""

    model_config = ConfigDict(strict=True, extra="forbid")
    checked: NonNegativeInt
    fetched: NonNegativeInt
    rates: dict[
        Annotated[str, Field(pattern=_MODEL)],
        Annotated[list[NonNegativeInt], Field(min_length=3, max_length=3)],
    ]

    @property
    def stale(self) -> bool:
        return self.checked != self.fetched or time.time() - self.fetched >= _DAY


class _StandardTable(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.standard = False
        self.selected = False
        self.text: list[str] = []
        self.row: list[str] = []
        self.rates: dict[str, list[int]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:  # noqa: ARG002
        if tag in {"th", "td", "h1", "h2", "h3"}:
            self.text.clear()
        elif tag == "tr":
            self.row = []

    def handle_data(self, data: str) -> None:
        self.text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h1", "h2", "h3"}:
            self.standard = "".join(self.text).strip() == "Standard credit rates"
        elif tag in {"th", "td"}:
            self.row.append(" ".join("".join(self.text).split()))
        elif tag == "table":
            self.selected = False
        elif tag == "tr" and self.standard:
            if self.row == _HEADER:
                self.selected = True
            elif self.selected and self.row:
                name, *prices = self.row
                model = name.lower().replace(" ", "-")
                if not re.fullmatch(_MODEL, model):
                    return
                if model in self.rates or len(self.row) != len(_HEADER):
                    raise ValueError("Ambiguous rate card")
                self.rates[model] = [_rate(price) for price in prices]


def _rate(price: str) -> int:
    if not re.fullmatch(r"(?:\d{1,9}|\d{1,3}(?:,\d{3}){1,2})(?:\.\d{1,3})?", price):
        raise ValueError("Unknown price format")
    whole, _, fraction = price.replace(",", "").partition(".")
    return int(whole + fraction.ljust(3, "0"))


def _fetch() -> dict[str, list[int]]:
    with contextlib.closing(HTTPSConnection("help.openai.com", timeout=3)) as conn:
        conn.request("GET", _ARTICLE)
        with conn.getresponse() as response:
            if response.status != HTTPStatus.OK:
                raise ValueError("Rate card unavailable")
            body = response.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise ValueError("Rate card too large")
    parser = _StandardTable()
    parser.feed(body.decode())
    parser.close()
    if not parser.rates or parser.selected:
        raise ValueError("Missing or incomplete Standard rate table")
    return parser.rates


def current() -> RateCard:
    """Check on demand, without letting pricing failures interrupt token accounting."""
    path = places.state() / "usage" / "codex-rates.json"
    with _lock:
        now = int(time.time())
        try:
            card = RateCard.model_validate_json(path.read_bytes())
            if 0 <= now - card.checked < _DAY:
                return card
        except (OSError, ValueError):
            card = RateCard(checked=0, fetched=0, rates={})
        card.checked = now
        try:
            card.rates = _fetch()
            card.fetched = now
        except (OSError, HTTPException, ValueError, AssertionError):
            pass
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic.writes(path, card.model_dump_json(), mode=0o600)
        return card
