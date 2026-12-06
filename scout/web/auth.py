"""Admin token check for approval, correction, watchlist and debug endpoints (G4).

The browser keeps the token in an HttpOnly, SameSite=Strict cookie after /admin login; scripts send the
X-Admin-Token header. There is no code path from the agent to these endpoints."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request

from scout.config import get_settings
from scout.guardrails import events

COOKIE = "scout_admin"


def token_ok(candidate: str | None) -> bool:
    expected = get_settings().scout_admin_token
    if expected is None or not candidate:
        return False
    return hmac.compare_digest(candidate.encode(), expected.get_secret_value().encode())


def is_admin(request: Request) -> bool:
    return token_ok(request.headers.get("x-admin-token") or request.cookies.get(COOKIE))


def require_admin(request: Request, x_admin_token: str | None = Header(default=None)) -> None:
    if not token_ok(x_admin_token or request.cookies.get(COOKIE)):
        events.record("G4", "admin_denied", raw_input=x_admin_token or "", path=request.url.path)
        raise HTTPException(status_code=401, detail="admin token required")
