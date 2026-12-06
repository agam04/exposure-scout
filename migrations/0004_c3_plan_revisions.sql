-- C3: one row per plan revision (F2 Plan panel). Appended during the run by scout_log.
CREATE TABLE IF NOT EXISTS plan_revisions (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    run_id      uuid        NOT NULL,
    revision    integer     NOT NULL,
    trigger     text        NOT NULL,
    triggers    jsonb       NOT NULL,
    before      jsonb       NOT NULL,
    after       jsonb       NOT NULL,
    rationale   text        NOT NULL
);
CREATE INDEX IF NOT EXISTS plan_revisions_run_idx ON plan_revisions (run_id, created_at);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scout_log') THEN
        GRANT INSERT ON plan_revisions TO scout_log;
    END IF;
END $$;
