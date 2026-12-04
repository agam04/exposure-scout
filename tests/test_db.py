"""Runs only when TEST_DATABASE_URL points at a real Postgres (CI service container or a Neon branch)."""

from __future__ import annotations

import os

import psycopg
import pytest

from scout.db import migrate

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [pytest.mark.db, pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")]


def test_migrate_is_idempotent() -> None:
    assert URL
    migrate(URL)
    assert migrate(URL) == []
    with psycopg.connect(URL) as conn:
        row = conn.execute("SELECT value FROM app_meta WHERE key = 'schema'").fetchone()
    assert row is not None
