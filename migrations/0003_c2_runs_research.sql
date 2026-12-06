-- C2: runs, per-round research records (F1 Retrieval panel), reports and findings.
-- runs/reports/findings: written by scout_writer only (web runner + persist node).
-- research_rounds: appended during the run by scout_log (INSERT only), like the other run telemetry.

CREATE TABLE IF NOT EXISTS runs (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    question      text        NOT NULL,
    target_cik    text        NOT NULL,
    target_name   text        NOT NULL,
    mode          text        NOT NULL DEFAULT 'agent' CHECK (mode IN ('agent', 'single_shot')),
    window_start  date        NOT NULL,
    window_end    date        NOT NULL,
    status        text        NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'running', 'awaiting_approval', 'published', 'rejected',
                                    'done', 'failed', 'budget_exceeded')),
    error         text,
    plan          jsonb
);
CREATE INDEX IF NOT EXISTS runs_created_idx ON runs (created_at DESC);
CREATE INDEX IF NOT EXISTS runs_target_idx ON runs (target_cik, created_at DESC);

CREATE TABLE IF NOT EXISTS research_rounds (
    id              uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      timestamptz NOT NULL DEFAULT now(),
    run_id          uuid        NOT NULL,
    sub_question_id text        NOT NULL,
    round           integer     NOT NULL,
    query           text        NOT NULL,
    data            jsonb       NOT NULL
);
CREATE INDEX IF NOT EXISTS research_rounds_run_idx ON research_rounds (run_id, created_at);

CREATE TABLE IF NOT EXISTS reports (
    id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at    timestamptz NOT NULL DEFAULT now(),
    run_id        uuid        NOT NULL REFERENCES runs (id),
    target_cik    text        NOT NULL,
    target_name   text        NOT NULL,
    status        text        NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'rejected')),
    published_at  timestamptz,
    summary       text        NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reports_target_idx ON reports (target_cik, created_at DESC);

CREATE TABLE IF NOT EXISTS findings (
    id              uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      timestamptz NOT NULL DEFAULT now(),
    report_id       uuid        NOT NULL REFERENCES reports (id),
    run_id          uuid        NOT NULL,
    target_cik      text        NOT NULL,
    exposed_company text        NOT NULL,
    exposed_cik     text,
    exposed_status  text        NOT NULL CHECK (exposed_status IN ('resolved', 'unresolved', 'undisclosed')),
    target_role     text        NOT NULL CHECK (target_role IN ('supplier', 'customer', 'competitor', 'partner')),
    quote           text        NOT NULL,
    passage_id      text        NOT NULL,
    accession       text        NOT NULL,
    doc_url         text        NOT NULL,
    form            text        NOT NULL,
    filing_date     date        NOT NULL,
    filer_cik       text        NOT NULL,
    filer_name      text        NOT NULL,
    excluded        boolean     NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS findings_report_idx ON findings (report_id);
CREATE INDEX IF NOT EXISTS findings_target_idx ON findings (target_cik, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scout_log') THEN
        GRANT INSERT ON research_rounds TO scout_log;
    END IF;
END $$;
