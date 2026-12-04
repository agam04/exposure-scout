from __future__ import annotations

from fastapi.testclient import TestClient

from scout.web.app import app

client = TestClient(app)


def test_healthz_is_cheap_and_green() -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_index_renders_with_timezone() -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "Exposure Scout" in r.text
    assert ("PST" in r.text) or ("PDT" in r.text)
