-- C1: filing cache, LLM call log, guardrail events.
-- These are written while the agent runs, by the append-only role scout_log (INSERT only, G4).
-- scout_agent_ro gets SELECT through the writer's default privileges.

CREATE TABLE IF NOT EXISTS filing_cache (
    accession   text        NOT NULL,
    doc_url     text        NOT NULL,
    cik         text,
    form        text,
    filing_date date,
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    text_sha256 text        NOT NULL,
    n_chars     integer     NOT NULL,
    sections    jsonb       NOT NULL,
    passages    jsonb       NOT NULL,
    PRIMARY KEY (accession, doc_url)
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    run_id      text,
    node        text        NOT NULL,
    model       text        NOT NULL,
    is_backup   boolean     NOT NULL DEFAULT false,
    tokens_in   integer,
    tokens_out  integer,
    latency_ms  integer     NOT NULL,
    ok          boolean     NOT NULL,
    error       text
);
CREATE INDEX IF NOT EXISTS llm_calls_run_idx ON llm_calls (run_id, created_at);

CREATE TABLE IF NOT EXISTS guardrail_events (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    rule        text        NOT NULL,
    run_id      text,
    input_hash  text,
    action      text        NOT NULL,
    detail      jsonb       NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS guardrail_events_run_idx ON guardrail_events (run_id, created_at);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scout_log') THEN
        GRANT INSERT ON filing_cache, llm_calls, guardrail_events TO scout_log;
    END IF;
END $$;
