from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

# Tests never read a developer's .env: no real credentials, no writes to the demo database.
os.environ["SCOUT_ENV_FILE"] = ""
for _k in ("DATABASE_URL_AGENT_RO", "DATABASE_URL_WRITER", "DATABASE_URL_LOG", "DATABASE_URL_CKPT", "NIM_API_KEY"):
    os.environ.pop(_k, None)
os.environ.setdefault("SCOUT_ENV", "test")
os.environ.setdefault("SEC_USER_AGENT", "Scout Tests tests@example.com")

ROOT = Path(__file__).resolve().parent.parent
ROLES = {"ro": "scout_agent_ro", "log": "scout_log", "writer": "scout_writer", "ckpt": "scout_ckpt"}
ENV_KEYS = {
    "ro": "DATABASE_URL_AGENT_RO",
    "log": "DATABASE_URL_LOG",
    "writer": "DATABASE_URL_WRITER",
    "ckpt": "DATABASE_URL_CKPT",
}
APP_TABLES = (
    "schema_migrations app_meta filing_cache llm_calls guardrail_events runs research_rounds reports findings "
    "plan_revisions watchlist corrections checkpoint_migrations checkpoints checkpoint_blobs checkpoint_writes"
).split()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _with(url: str, *, db: str | None = None, user: str | None = None, pw: str | None = None) -> str:
    p = urlsplit(url)
    host = f"{p.hostname}:{p.port}" if p.port else str(p.hostname)
    netloc = f"{user or p.username}:{pw or p.password}@{host}"
    return urlunsplit((p.scheme, netloc, f"/{db}" if db else p.path, p.query, ""))


def _dotenv() -> dict[str, str]:
    out = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


@pytest.fixture(scope="session")
def pg_urls() -> Iterator[dict[str, str]]:
    """Role URLs for a real Postgres. Two sources:
    - SCOUT_TEST_NEON=1: the separate `scout_test` database on Neon (never the demo database).
    - TEST_DATABASE_URL (superuser, e.g. the CI service container): roles are created here."""
    import psycopg

    from scout.db import migrate, setup_checkpointer

    if os.environ.get("SCOUT_TEST_NEON") == "1":
        e = _dotenv()
        urls = {r: _with(e[k], db="scout_test") for r, k in ENV_KEYS.items()}
    elif os.environ.get("TEST_DATABASE_URL"):
        admin = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(admin, autocommit=True) as c:
            row = c.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()
            if not row or not row[0]:
                pytest.skip("TEST_DATABASE_URL is not a superuser")
            for role in ROLES.values():
                if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                    c.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'test-only-pw'")
            dbname = urlsplit(admin).path.lstrip("/")
            c.execute(f"GRANT CONNECT ON DATABASE {dbname} TO {', '.join(ROLES.values())}")
            c.execute("GRANT USAGE, CREATE ON SCHEMA public TO scout_writer")
            c.execute("GRANT USAGE ON SCHEMA public TO scout_agent_ro, scout_log, scout_ckpt")
            for t in APP_TABLES:
                c.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
        urls = {r: _with(admin, user=role, pw="test-only-pw") for r, role in ROLES.items()}
        with psycopg.connect(urls["writer"], autocommit=True) as c:
            c.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO scout_agent_ro")
    else:
        pytest.skip("no test database (set SCOUT_TEST_NEON=1 or TEST_DATABASE_URL)")
    migrate(urls["writer"])
    asyncio.run(setup_checkpointer(urls["writer"]))
    yield urls


@pytest.fixture
def pg_env(pg_urls: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """Point the app's settings at the test database for one test."""
    from scout.config import get_settings

    for r, k in ENV_KEYS.items():
        monkeypatch.setenv(k, pg_urls[r])
    get_settings.cache_clear()
    yield pg_urls
    get_settings.cache_clear()
