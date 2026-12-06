-- C4: long-term memory (F3). Written only by scout_writer through the authenticated web UI.
-- Recall is deterministic SQL keyed by target CIK, newest first; newest correction per pair wins.

CREATE TABLE IF NOT EXISTS watchlist (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    target_cik  text        NOT NULL,
    target_name text        NOT NULL,
    note        text        NOT NULL DEFAULT '' CHECK (length(note) <= 280)
);
CREATE INDEX IF NOT EXISTS watchlist_target_idx ON watchlist (target_cik, created_at DESC);

CREATE TABLE IF NOT EXISTS corrections (
    id                uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at        timestamptz NOT NULL DEFAULT now(),
    target_cik        text        NOT NULL,
    counterparty      text        NOT NULL,           -- exposed company name as shown in the finding
    counterparty_key  text        NOT NULL,           -- CIK if resolved, else normalized name
    relationship_type text        NOT NULL CHECK (relationship_type IN ('supplier', 'customer', 'competitor', 'partner')),
    verdict           text        NOT NULL CHECK (verdict IN ('wrong', 'right')),
    note              text        NOT NULL DEFAULT '' CHECK (length(note) <= 280),
    note_flagged      boolean     NOT NULL DEFAULT false,  -- G7: note matched the injection detector
    finding_id        uuid
);
CREATE INDEX IF NOT EXISTS corrections_target_idx ON corrections (target_cik, counterparty_key, relationship_type, created_at DESC);
