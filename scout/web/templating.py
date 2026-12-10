"""One Jinja environment, with filters that always show the timezone (A3 lost points on a date)."""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from scout.config import get_settings
from scout.timeutil import display, display_filing_date

templates = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")


def _when(dt: datetime | None) -> str:
    return display(dt, get_settings().display_tz) if dt else ""


def _filed(d: date | str | None) -> str:
    if d is None:
        return ""
    return display_filing_date(d if isinstance(d, date) else date.fromisoformat(d))


templates.env.filters["when"] = _when
templates.env.filters["filed"] = _filed
templates.env.globals["sha"] = get_settings().git_sha
templates.env.globals["revision"] = os.environ.get("K_REVISION", "local")
