"""G4 against a real Postgres: agent role reads only, log role appends only, writer migrates.

Two ways to run:
- CI: TEST_DATABASE_URL is a superuser on a throwaway DB. The test creates the three roles itself.
- Neon: set TEST_URL_RO, TEST_URL_LOG, TEST_URL_WRITER to the real role URLs.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from scout.db import migrate

pytestmark = pytest.mark.db


def _role_url(admin: str, user: str) -> str:
    p = urlsplit(admin)
    host = f"{p.hostname}:{p.port}" if p.port else str(p.hostname)
    return urlunsplit((p.scheme, f"{user}:test-only-pw@{host}", p.path, p.query, ""))


@pytest.fixture(scope="module")
def urls() -> Iterator[dict[str, str]]:
    if all(os.environ.get(k) for k in ("TEST_URL_RO", "TEST_URL_LOG", "TEST_URL_WRITER")):
        u = {r: os.environ[f"TEST_URL_{r.upper()}"] for r in ("ro", "log", "writer")}
        migrate(u["writer"])
        yield u
        return
    admin = os.environ.get("TEST_DATABASE_URL")
    if not admin:
        pytest.skip("no test database configured")
    with psycopg.connect(admin, autocommit=True) as c:
        if not c.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:  # type: ignore[index]
            pytest.skip("TEST_DATABASE_URL is not a superuser; cannot create roles")
        for r in ("scout_writer", "scout_agent_ro", "scout_log"):
            if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (r,)).fetchone():
                c.execute(f"CREATE ROLE {r} LOGIN PASSWORD 'test-only-pw'")
        dbname = urlsplit(admin).path.lstrip("/")
        c.execute(f"GRANT CONNECT ON DATABASE {dbname} TO scout_writer, scout_agent_ro, scout_log")
        c.execute("GRANT USAGE, CREATE ON SCHEMA public TO scout_writer")
        c.execute("GRANT USAGE ON SCHEMA public TO scout_agent_ro, scout_log")
    u = {
        "writer": _role_url(admin, "scout_writer"),
        "ro": _role_url(admin, "scout_agent_ro"),
        "log": _role_url(admin, "scout_log"),
    }
    with psycopg.connect(u["writer"], autocommit=True) as c:
        c.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO scout_agent_ro")
    # Tables created by an earlier test as the superuser are not owned by the writer: start clean.
    with psycopg.connect(admin, autocommit=True) as c:
        for t in ("schema_migrations", "app_meta", "filing_cache", "llm_calls", "guardrail_events"):
            c.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    migrate(u["writer"])
    yield u


def allowed(url: str, stmt: str) -> bool:
    with psycopg.connect(url) as c:
        try:
            c.execute(stmt)
            return True
        except psycopg.errors.InsufficientPrivilege:
            return False
        finally:
            c.rollback()


INS_EVENT = "INSERT INTO guardrail_events (rule, action) VALUES ('test', 'probe')"


def test_agent_role_reads_but_cannot_write(urls: dict[str, str]) -> None:
    assert allowed(urls["ro"], "SELECT count(*) FROM filing_cache")
    assert allowed(urls["ro"], "SELECT count(*) FROM guardrail_events")
    assert not allowed(urls["ro"], INS_EVENT)
    assert not allowed(urls["ro"], "UPDATE app_meta SET value = 'x'")
    assert not allowed(urls["ro"], "CREATE TABLE evil (i int)")


def test_log_role_appends_only(urls: dict[str, str]) -> None:
    assert allowed(urls["log"], INS_EVENT)
    assert not allowed(urls["log"], "SELECT * FROM guardrail_events")
    assert not allowed(urls["log"], "UPDATE guardrail_events SET action = 'x'")
    assert not allowed(urls["log"], "DELETE FROM llm_calls")
    assert not allowed(urls["log"], "INSERT INTO app_meta (key, value) VALUES ('a', 'b')")


def test_log_role_cache_insert_on_conflict(urls: dict[str, str]) -> None:
    stmt = (
        "INSERT INTO filing_cache (accession, doc_url, text_sha256, n_chars, sections, passages)"
        " VALUES ('t-1', 'u', 'h', 1, '[]', '[]') ON CONFLICT DO NOTHING"
    )
    assert allowed(urls["log"], stmt)
