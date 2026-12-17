-- T96: scrubbed, ordered transcript of every harness run. seq is gapless per run, starting at 1.
CREATE TABLE IF NOT EXISTS run_transcripts (
    run_id     TEXT        NOT NULL,
    seq        INTEGER     NOT NULL,
    role       TEXT        NOT NULL CHECK (role IN ('system','user','assistant','tool_use','tool_result','result')),
    content    JSONB       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, seq)
);
