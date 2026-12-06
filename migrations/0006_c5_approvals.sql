-- C5: human approvals (F4). Decisions are written only by the authenticated approval endpoint (writer).
ALTER TABLE runs ADD COLUMN IF NOT EXISTS pending_gate text CHECK (pending_gate IN ('publish', 'budget'));
ALTER TABLE runs ADD COLUMN IF NOT EXISTS gate_payload jsonb;

CREATE TABLE IF NOT EXISTS approvals (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    run_id      uuid        NOT NULL REFERENCES runs (id),
    gate        text        NOT NULL CHECK (gate IN ('publish', 'budget')),
    decision    text        NOT NULL CHECK (decision IN ('approve', 'reject')),
    excluded    jsonb       NOT NULL DEFAULT '[]'::jsonb,
    actor       text        NOT NULL,   -- 'admin-ui' or 'admin-api'; never the agent
    client_hash text
);
CREATE INDEX IF NOT EXISTS approvals_run_idx ON approvals (run_id, created_at);
