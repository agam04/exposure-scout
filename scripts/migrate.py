"""Apply SQL migrations with the writer role.  Usage: python scripts/migrate.py"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncio  # noqa: E402

from scout.db import dsn, migrate, setup_checkpointer  # noqa: E402

if __name__ == "__main__":
    applied = migrate(dsn("writer"))
    print("applied:", ", ".join(applied) if applied else "nothing new")
    asyncio.run(setup_checkpointer(dsn("writer")))
    print("checkpointer tables ready")
    sys.exit(0)
