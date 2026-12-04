-- C0: only a liveness table, so the migration path and role grants are proven end to end.
-- Real tables (runs, findings, corrections, ...) arrive in later phases.
CREATE TABLE IF NOT EXISTS app_meta (
    key text PRIMARY KEY,
    value text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO app_meta (key, value) VALUES ('schema', 'c0') ON CONFLICT (key) DO NOTHING;
