"""Where a tool's figures came from: the pages, the period covered, the raw inputs, and when they were fetched.

Each tool attaches one SourceInfo to its result. It is shown to the user as a reference and is never
sent to Gemini (src/nodes/synthesize.py leaves it out of the data dict)."""

from datetime import date, datetime, timezone
from typing import Literal, Optional
from urllib.parse import quote

import pandas as pd
from pydantic import BaseModel

PUBLISHER = "Yahoo Finance (via yfinance)"


class Link(BaseModel):
    label: str
    url: str


class RawFigure(BaseModel):
    """A value read straight from the source, before any calculation."""

    label: str
    value: float
    kind: Literal["price", "money", "volume"]  # how to display it: $12.34, $1.2B, 1.2M


class SourceInfo(BaseModel):
    title: str
    publisher: str = PUBLISHER
    links: list[Link]
    period_kind: Literal["daily", "annual", "none"]
    period_start: Optional[date] = None  # daily: first trading day; annual: prior fiscal year end
    period_end: Optional[date] = None  # daily: last trading day; annual: latest fiscal year end
    fetched_at: datetime
    inputs: list[RawFigure]
    methods: dict[str, str]  # field -> how it was calculated, e.g. "Gross Profit ÷ Total Revenue"


def yahoo_url(ticker: str, page: str) -> str:
    """A Yahoo Finance quote page, e.g. page="history" or "financials"."""
    return f"https://finance.yahoo.com/quote/{quote(ticker, safe='')}/{page}/"


def as_date(value: object) -> Optional[date]:
    """A pandas index or column label as a date, or None if it isn't one."""
    try:
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    return None if pd.isna(stamp) else stamp.date()


def now() -> datetime:
    return datetime.now(timezone.utc)
