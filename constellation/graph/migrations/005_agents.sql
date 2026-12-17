-- T44: agent registry and run records. No schedule/cron columns by design.
CREATE TABLE IF NOT EXISTS agent_defs (
    key        TEXT        PRIMARY KEY,
    definition JSONB       NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id          TEXT        PRIMARY KEY,
    agent_key   TEXT        NOT NULL REFERENCES agent_defs(key),
    status      TEXT        NOT NULL CHECK (status IN ('running','succeeded','failed','capped')),
    trigger     TEXT        NOT NULL DEFAULT 'manual',
    instruction TEXT        NOT NULL DEFAULT '',
    steps       INTEGER     NOT NULL DEFAULT 0,
    cost_usd    DOUBLE PRECISION,
    outcome     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    reason      TEXT,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS agent_runs_agent_idx ON agent_runs (agent_key, started_at DESC);
