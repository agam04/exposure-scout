"""Create `scout_test` next to `scout` on Neon (same roles, separate data) so DB tests never touch the
memory the demo uses. Prints no secrets.

Usage: python scripts/setup_test_db.py
Then run DB tests with: SCOUT_TEST_NEON=1 python -m pytest -m db
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scout.db import migrate, setup_checkpointer  # noqa: E402

DB = "scout_test"


def env() -> dict[str, str]:
    out = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def with_db(url: str, db: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, f"/{db}", p.query, ""))


def main() -> int:
    e = env()
    owner = e["NEON_OWNER_URL"]
    with psycopg.connect(owner, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,)).fetchone():
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
            print("created", DB)
    with psycopg.connect(with_db(owner, DB), autocommit=True) as c:
        c.execute(f"GRANT CONNECT ON DATABASE {DB} TO scout_writer, scout_agent_ro, scout_log, scout_ckpt")
        c.execute("GRANT USAGE, CREATE ON SCHEMA public TO scout_writer")
        c.execute("GRANT USAGE ON SCHEMA public TO scout_agent_ro, scout_log, scout_ckpt")
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    w = with_db(e["DATABASE_URL_WRITER"], DB)
    with psycopg.connect(w, autocommit=True) as c:
        c.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO scout_agent_ro")
    print("migrations:", migrate(w) or "nothing new")
    asyncio.run(setup_checkpointer(w))
    print("ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
