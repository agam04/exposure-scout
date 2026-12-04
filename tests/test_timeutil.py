"""A3 lost points on a wrong date. These pin the display rules down."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from scout.timeutil import display, display_filing_date, to_utc

LA = "America/Los_Angeles"


def test_near_midnight_utc_shows_previous_day_in_la() -> None:
    # 2026-12-04 00:30 UTC is still 2026-12-03 in Los Angeles (PST, UTC-8).
    dt = datetime(2026, 12, 4, 0, 30, tzinfo=UTC)
    assert display(dt, LA) == "2026-12-03 16:30 PST"


def test_summer_uses_pdt() -> None:
    dt = datetime(2026, 7, 1, 6, 59, tzinfo=UTC)
    assert display(dt, LA) == "2026-06-30 23:59 PDT"


def test_dst_switch_day() -> None:
    # US DST ends 2026-11-01 09:00 UTC (02:00 PDT -> 01:00 PST).
    before = datetime(2026, 11, 1, 8, 59, tzinfo=UTC)
    after = before + timedelta(minutes=2)
    assert display(before, LA).endswith("PDT")
    assert display(after, LA).endswith("PST")


def test_naive_datetimes_are_refused() -> None:
    with pytest.raises(ValueError):
        display(datetime(2026, 1, 1), LA)
    with pytest.raises(ValueError):
        to_utc(datetime(2026, 1, 1))


def test_filing_date_is_shown_as_reported() -> None:
    assert display_filing_date(date(2025, 2, 14)) == "2025-02-14"
