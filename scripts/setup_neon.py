"""One-time Neon setup from the owner URL in .env: create database `scout`, roles scout_writer,
scout_agent_ro and scout_log (G4) with generated passwords, write DATABASE_URL_* into .env.
Prints no secrets.

Usage: python scripts/setup_neon.py   (safe to rerun: existing roles keep their passwords)
"""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

ENV = Path(__file__).resolve().parent.parent / ".env"
DB = "scout"


def read_env() -> dict[str, str]:
    out = {}
    for line in ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def set_env(key: str, value: str) -> None:
    text = ENV.read_text()
    line = f"{key}={value}"
    pat = re.compile(rf"^{re.escape(key)}=.*$", re.M)
    text = pat.sub(lambda _: line, text) if pat.search(text) else text.rstrip() + "\n" + line + "\n"
    ENV.write_text(text)


def url_for(owner_url: str, user: str, password: str, db: str) -> str:
    p = urlsplit(owner_url)
    netloc = f"{quote(user)}:{quote(password)}@{p.hostname}" + (f":{p.port}" if p.port else "")
    return urlunsplit((p.scheme, netloc, f"/{db}", p.query, ""))


def main() -> int:
    env = read_env()
    owner = env.get("NEON_OWNER_URL", "")
    if not owner:
        print("NEON_OWNER_URL is empty in .env", file=sys.stderr)
        return 1

    with psycopg.connect(owner, autocommit=True, connect_timeout=15) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB,)).fetchone():
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
            print(f"created database {DB}")
        roles = (
            ("scout_writer", "DATABASE_URL_WRITER"),
            ("scout_agent_ro", "DATABASE_URL_AGENT_RO"),
            ("scout_log", "DATABASE_URL_LOG"),  # append-only: INSERT on cache/log tables
            ("scout_ckpt", "DATABASE_URL_CKPT"),  # LangGraph checkpoint tables only
        )
        for role, key in roles:
            exists = c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if exists and "CHANGE_ME" not in env.get(key, "CHANGE_ME"):
                print(f"role {role} exists, keeping its password")
                continue
            pw = secrets.token_urlsafe(24)
            verb = "ALTER" if exists else "CREATE"
            c.execute(sql.SQL(verb + " ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(pw)))
            set_env(key, url_for(owner, role, pw, DB))
            print(f"{verb.lower()}d role {role}, wrote {key} to .env")

    owner_scout = url_for(owner, urlsplit(owner).username or "", urlsplit(owner).password or "", DB)
    with psycopg.connect(owner_scout, autocommit=True, connect_timeout=15) as c:
        c.execute(f"GRANT CONNECT ON DATABASE {DB} TO scout_writer, scout_agent_ro, scout_log, scout_ckpt")
        c.execute("GRANT USAGE, CREATE ON SCHEMA public TO scout_writer")
        c.execute("GRANT USAGE ON SCHEMA public TO scout_agent_ro, scout_log, scout_ckpt")
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")

    # The writer sets default privileges itself, so every table it creates is readable by the agent.
    with psycopg.connect(read_env()["DATABASE_URL_WRITER"], autocommit=True, connect_timeout=15) as c:
        c.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO scout_agent_ro")
        c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO scout_agent_ro")
        # scout_log INSERT grants live in the migrations that create its tables.
    print("grants done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
