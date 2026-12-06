"""Admin token check for approval, correction and debug endpoints (G4)."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from scout.config import get_settings
from scout.guardrails import events


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    expected = get_settings().scout_admin_token
    if (
        expected is None
        or not x_admin_token
        or not hmac.compare_digest(x_admin_token.encode(), expected.get_secret_value().encode())
    ):
        events.record("G4", "admin_denied", raw_input=x_admin_token or "")
        raise HTTPException(status_code=401, detail="admin token required")
