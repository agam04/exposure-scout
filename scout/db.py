"""Postgres access. Three roles (G4): the agent reads with scout_agent_ro, persist and approvals write
with scout_writer, and the cache/LLM log/guardrail log append with scout_log (INSERT only).

Connections are opened per call for now. A pool comes in when the agent lands.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import psycopg

from scout.config import get_settings

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"

# CAPMAP:G4:start
Role = Literal["ro", "writer", "log", "ckpt"]


def dsn(role: Role) -> str:
    s = get_settings()
    secret = {
        "ro": s.database_url_agent_ro,
        "writer": s.database_url_writer,
        "log": s.database_url_log,
        "ckpt": s.database_url_ckpt,
    }[role]
    if secret is None:
        raise RuntimeError(f"no database URL configured for role {role}")
    return secret.get_secret_value()


@contextmanager
def connect(role: Role) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    with psycopg.connect(dsn(role), connect_timeout=10) as conn:
        if role == "ro":
            conn.read_only = True
        yield conn


# CAPMAP:G4:end


def migrate(conninfo: str) -> list[str]:
    """Apply migrations/*.sql in name order, once each. Returns the files applied this call."""
    applied: list[str] = []
    with psycopg.connect(conninfo, connect_timeout=10, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations").fetchall()}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)
    return applied


CHECKPOINT_TABLES = ("checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes")


async def setup_checkpointer(writer_url: str) -> None:
    """Create LangGraph's checkpoint tables as the writer (owner), then give scout_ckpt access to
    those tables only. Idempotent."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(writer_url) as saver:
        await saver.setup()
    async with await psycopg.AsyncConnection.connect(writer_url, autocommit=True) as conn:
        cur = await conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'scout_ckpt'")
        if await cur.fetchone():
            await conn.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON " + ", ".join(CHECKPOINT_TABLES) + " TO scout_ckpt"
            )
