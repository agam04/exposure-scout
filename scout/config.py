"""App settings, read from the environment (.env locally, Secret Manager on Cloud Run)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # SCOUT_ENV_FILE="" disables .env (the test suite sets this so tests never see real credentials).
    model_config = SettingsConfigDict(env_file=os.environ.get("SCOUT_ENV_FILE", ".env") or None, extra="ignore")

    # Postgres (Neon). Two roles, see AGENTS.md G4. Optional at boot so /health never needs the DB.
    database_url_agent_ro: SecretStr | None = None
    database_url_writer: SecretStr | None = None
    # Append-only: INSERT on filing_cache, llm_calls, guardrail_events.
    database_url_log: SecretStr | None = None
    # LangGraph checkpoints only: SELECT/INSERT/UPDATE/DELETE on the checkpoint tables.
    database_url_ckpt: SecretStr | None = None

    # NVIDIA NIM
    nim_api_key: SecretStr | None = None
    nim_base_url: str = "https://integrate.api.nvidia.com/v1"
    model_plan: str = ""
    model_extract: str = ""
    model_grade: str = ""
    model_backup: str = ""
    # Hosted NIM (integrate.api.nvidia.com) rejects nvext.guided_json with 400; response_format works (2026-12-06).
    nim_structured_mode: Literal["nvext", "response_format", "prompt"] = "response_format"
    llm_timeout_s: float = 90.0
    llm_temperature: float = 0.1
    # Reasoning models spend most output tokens thinking before the JSON; 2048 truncated replies.
    llm_max_output_tokens: int = 8192

    # SEC fair access: real name + contact in the User-Agent.
    sec_user_agent: str = ""
    sec_max_rps: float = 5.0

    # G5 limits
    max_rounds: int = 3
    max_subquestions: int = 4
    max_revisions: int = 3
    max_tokens_per_run: int = 150_000
    api_rate_limit_per_min: int = 30

    scout_admin_token: SecretStr | None = None
    display_tz: str = "America/Los_Angeles"

    scout_env: Literal["local", "test", "prod"] = "prod"
    scout_guardrails: Literal["on", "off"] = "on"
    scout_fixtures: Literal["on", "off"] = "off"

    git_sha: str = "dev"

    @model_validator(mode="after")
    def _test_switches_only_local(self) -> Settings:
        # Guardrails off and fixture sources exist only for the attack harness on a laptop.
        if self.scout_env != "local":
            if self.scout_guardrails == "off":
                raise ValueError("SCOUT_GUARDRAILS=off is refused unless SCOUT_ENV=local")
            if self.scout_fixtures == "on":
                raise ValueError("SCOUT_FIXTURES=on is refused unless SCOUT_ENV=local")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
