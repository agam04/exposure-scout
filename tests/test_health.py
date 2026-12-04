from __future__ import annotations

from fastapi.testclient import TestClient

from scout.web.app import app

client = TestClient(app)


def test_health_is_cheap_and_green() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_index_renders_with_timezone() -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "Exposure Scout" in r.text
    assert ("PST" in r.text) or ("PDT" in r.text)


def test_ready_reports_error_class_without_dsn(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from scout import db

    def boom(role: str):  # type: ignore[no-untyped-def]
        raise RuntimeError("postgresql://user:secret@host/db")

    monkeypatch.setattr(db, "connect", boom)
    r = client.get("/ready")
    assert r.status_code == 503
    assert r.json() == {"db": "error", "error": "RuntimeError"}
    assert "secret" not in r.text
