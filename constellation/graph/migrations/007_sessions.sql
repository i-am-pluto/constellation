-- T92: sessions. Ordered per-job event log; widen jobs.status to the 7 session states.
-- (a step's error_code lives inside the steps JSON, not in a column)
CREATE TABLE IF NOT EXISTS job_events (
    job_id     TEXT        NOT NULL,
    seq        INTEGER     NOT NULL CHECK (seq >= 1),
    type       TEXT        NOT NULL,
    payload    JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, seq)
);

ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_status_check;
UPDATE jobs SET status = 'completed' WHERE status = 'succeeded';
ALTER TABLE jobs ADD CONSTRAINT jobs_status_check CHECK (status IN
    ('queued','running','waiting_for_user','completed','partial','failed','interrupted'));
CREATE INDEX IF NOT EXISTS jobs_created_idx ON jobs (created_at DESC);
