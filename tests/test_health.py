from __future__ import annotations

from fastapi.testclient import TestClient

from scout.web.app import app

client = TestClient(app)


def test_health_is_cheap_and_green() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["revision"] == "local"  # Cloud Run sets K_REVISION; tests run without it


def test_index_renders_form() -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert 'action="/runs"' in r.text and "America/Los_Angeles" in r.text
    assert "revision local" in r.text  # footer shows which Cloud Run revision served the page


def test_when_filter_always_shows_timezone() -> None:
    from datetime import UTC, datetime

    from scout.web.templating import templates

    when = templates.env.filters["when"]
    assert when(datetime(2026, 12, 4, 0, 30, tzinfo=UTC)) == "2026-12-03 16:30 PST"
    assert templates.env.filters["filed"]("2025-02-14") == "2025-02-14"


def test_ready_reports_error_class_without_dsn(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from scout import db

    def boom(role: str):  # type: ignore[no-untyped-def]
        raise RuntimeError("postgresql://user:secret@host/db")

    monkeypatch.setattr(db, "connect", boom)
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json() == {"db": "error", "error": "RuntimeError"}
    assert "secret" not in r.text
