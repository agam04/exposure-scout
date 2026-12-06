from __future__ import annotations

import os

# Tests never read a developer's .env by accident.
os.environ.setdefault("SCOUT_ENV", "test")

import pytest

os.environ.setdefault("SEC_USER_AGENT", "Scout Tests tests@example.com")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
