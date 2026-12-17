-- T30: incremental scan cache. Only scan_state lives here (code_facts is created by 001, T10).
CREATE TABLE IF NOT EXISTS scan_state (
    repo_id      TEXT        NOT NULL,
    path         TEXT        NOT NULL,
    content_hash TEXT        NOT NULL,
    scan_id      TEXT        NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (repo_id, path)
);
