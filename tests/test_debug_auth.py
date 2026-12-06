from __future__ import annotations

from fastapi.testclient import TestClient

from scout.config import get_settings
from scout.guardrails import events
from scout.web.app import app

client = TestClient(app)


def test_debug_endpoints_need_admin_token(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SCOUT_ADMIN_TOKEN", "right-token")
    get_settings.cache_clear()
    sink = events.LogOnlySink()
    events.set_default_sink(sink)
    try:
        for path in ("/debug/edgar/search?q=x", "/debug/edgar/fetch?url=x", "/debug/edgar/resolve?name=x"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"X-Admin-Token": "wrong"}).status_code == 401
        assert {e["rule"] for e in sink.events} == {"G4"}
        assert all(e["input_hash"] != "wrong" for e in sink.events)  # token is hashed, never stored
    finally:
        get_settings.cache_clear()


def test_debug_fetch_rejects_non_archive_url(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("SCOUT_ADMIN_TOKEN", "right-token")
    get_settings.cache_clear()
    try:
        r = client.get(
            "/debug/edgar/fetch?url=https://evil.example/x", headers={"X-Admin-Token": "right-token"}
        )
        assert r.status_code == 502 and r.json()["detail"]["kind"] == "bad_doc_url"
    finally:
        get_settings.cache_clear()
