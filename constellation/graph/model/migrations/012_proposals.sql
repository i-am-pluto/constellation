-- Proposals: changes the agent suggests in a chat and a person accepts or rejects.
-- kind graph_change: a node or edge to write as a user fact; answer: an answer to an open question;
-- vendor_write: one write tool call on a vendor (for example posting to Slack).
CREATE TABLE IF NOT EXISTS proposals (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT,
    kind        TEXT        NOT NULL CHECK (kind IN ('graph_change', 'answer', 'vendor_write')),
    payload     JSONB       NOT NULL,
    reason      TEXT        NOT NULL DEFAULT '',
    status      TEXT        NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'accepted', 'rejected', 'applied', 'failed')),
    outcome     JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ,
    decided_by  TEXT
);
CREATE INDEX IF NOT EXISTS idx_proposals_chat ON proposals (chat_id, created_at);
