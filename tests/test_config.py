from __future__ import annotations

import pytest
from pydantic import ValidationError

from scout.config import Settings


def test_guardrails_off_refused_outside_local() -> None:
    with pytest.raises(ValidationError):
        Settings(scout_env="prod", scout_guardrails="off", _env_file=None)  # type: ignore[call-arg]


def test_fixtures_refused_outside_local() -> None:
    with pytest.raises(ValidationError):
        Settings(scout_env="test", scout_fixtures="on", _env_file=None)  # type: ignore[call-arg]


def test_guardrails_off_allowed_locally() -> None:
    s = Settings(scout_env="local", scout_guardrails="off", _env_file=None)  # type: ignore[call-arg]
    assert s.scout_guardrails == "off"


def test_secrets_do_not_print() -> None:
    s = Settings(nim_api_key="nvapi-secret", _env_file=None)  # type: ignore[call-arg]
    assert "nvapi-secret" not in repr(s)
