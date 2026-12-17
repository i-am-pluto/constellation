-- T41: background jobs (onboarding). `steps` holds per-layer status and counts.
CREATE TABLE IF NOT EXISTS jobs (
    id         TEXT        PRIMARY KEY,
    kind       TEXT        NOT NULL,
    status     TEXT        NOT NULL CHECK (status IN ('queued','running','succeeded','failed')),
    subject_id TEXT,
    params     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    steps      JSONB       NOT NULL DEFAULT '[]'::jsonb,
    error      TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_subject_idx ON jobs (subject_id, created_at DESC);
