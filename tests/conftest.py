from __future__ import annotations

import os

# Tests never read a developer's .env by accident.
os.environ.setdefault("SCOUT_ENV", "test")
