-- Loops: scheduled agents a person accepted in chat, and the report each run leaves.
CREATE TABLE IF NOT EXISTS loops (
    id              TEXT PRIMARY KEY,
    name            TEXT        NOT NULL,
    instruction     TEXT        NOT NULL,
    application_ids JSONB       NOT NULL,
    schedule        JSONB       NOT NULL,
    max_budget_usd  DOUBLE PRECISION NOT NULL,
    chat_id         TEXT,                                   -- where it was planned; its proposals land there
    enabled         BOOLEAN     NOT NULL DEFAULT true,
    running         BOOLEAN     NOT NULL DEFAULT false,
    next_run_at     TIMESTAMPTZ NOT NULL,
    last_run_at     TIMESTAMPTZ,
    last_status     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS loop_reports (
    id             TEXT PRIMARY KEY,
    loop_id        TEXT        NOT NULL REFERENCES loops(id) ON DELETE CASCADE,
    application_id TEXT,
    run_id         TEXT,
    status         TEXT        NOT NULL CHECK (status IN ('ok', 'partial', 'no_data', 'failed')),
    markdown       TEXT        NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_loop_reports ON loop_reports (loop_id, created_at DESC);

ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_kind_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_kind_check
    CHECK (kind IN ('graph_change', 'answer', 'vendor_write', 'loop'));
