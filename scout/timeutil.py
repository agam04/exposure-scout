"""Dates are a feature (A3 lost points here). Store UTC, display with an explicit timezone."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime: refuse to guess its timezone")
    return dt.astimezone(UTC)


def display(dt: datetime, tz: str) -> str:
    """Format an aware datetime in the display timezone with the zone name, e.g. '2026-12-03 14:05 PST'."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime: refuse to guess its timezone")
    local = dt.astimezone(ZoneInfo(tz))
    return local.strftime("%Y-%m-%d %H:%M %Z")


def display_filing_date(d: date) -> str:
    """Filing dates are calendar dates from EDGAR. Show them exactly as reported, no tz shift."""
    return d.isoformat()
