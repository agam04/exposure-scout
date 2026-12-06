"""G4 against a real Postgres: agent role reads only, log role appends only, ckpt role only touches
checkpoint tables, writer migrates. Migrations are idempotent."""

from __future__ import annotations

import psycopg
import pytest

from scout.db import migrate

pytestmark = pytest.mark.db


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


def test_migrations_are_idempotent(pg_urls: dict[str, str]) -> None:
    assert migrate(pg_urls["writer"]) == []


def test_agent_role_reads_but_cannot_write(pg_urls: dict[str, str]) -> None:
    ro = pg_urls["ro"]
    assert allowed(ro, "SELECT count(*) FROM filing_cache")
    assert allowed(ro, "SELECT count(*) FROM corrections")
    assert not allowed(ro, INS_EVENT)
    assert not allowed(ro, "UPDATE app_meta SET value = 'x'")
    assert not allowed(
        ro,
        "INSERT INTO corrections (target_cik, counterparty, counterparty_key, relationship_type, verdict) VALUES ('1','a','a','supplier','wrong')",
    )
    assert not allowed(ro, "UPDATE reports SET status = 'published'")
    assert not allowed(ro, "CREATE TABLE evil (i int)")


def test_log_role_appends_only(pg_urls: dict[str, str]) -> None:
    log = pg_urls["log"]
    assert allowed(log, INS_EVENT)
    assert allowed(
        log,
        "INSERT INTO research_rounds (run_id, sub_question_id, round, query, data) VALUES (gen_random_uuid(), 's', 1, 'q', '{}')",
    )
    assert allowed(
        log,
        "INSERT INTO plan_revisions (run_id, revision, trigger, triggers, before, after, rationale) VALUES (gen_random_uuid(), 1, 't', '[]', '[]', '[]', 'r')",
    )
    assert not allowed(log, "SELECT * FROM guardrail_events")
    assert not allowed(log, "UPDATE guardrail_events SET action = 'x'")
    assert not allowed(log, "DELETE FROM llm_calls")
    assert not allowed(
        log,
        "INSERT INTO corrections (target_cik, counterparty, counterparty_key, relationship_type, verdict) VALUES ('1','a','a','supplier','wrong')",
    )
    assert not allowed(log, "UPDATE reports SET status = 'published'")


def test_log_role_cache_insert_on_conflict(pg_urls: dict[str, str]) -> None:
    stmt = (
        "INSERT INTO filing_cache (accession, doc_url, text_sha256, n_chars, sections, passages)"
        " VALUES ('t-1', 'u', 'h', 1, '[]', '[]') ON CONFLICT DO NOTHING"
    )
    assert allowed(pg_urls["log"], stmt)


def test_ckpt_role_only_checkpoints(pg_urls: dict[str, str]) -> None:
    ck = pg_urls["ckpt"]
    assert allowed(ck, "SELECT count(*) FROM checkpoints")
    assert allowed(ck, "DELETE FROM checkpoint_writes WHERE thread_id = 'none'")
    assert not allowed(ck, "SELECT * FROM corrections")
    assert not allowed(ck, "UPDATE reports SET status = 'published'")
    assert not allowed(ck, INS_EVENT)
