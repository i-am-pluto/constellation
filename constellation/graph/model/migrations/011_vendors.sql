-- Vendors: the outside tools Constellation can reach (Notion, Slack, ...), each an MCP server or a Claude plugin.
-- tools: [{server, name, description, access, access_overridden}]; skills: [{name, description, path}].
CREATE TABLE IF NOT EXISTS vendors (
    id          TEXT PRIMARY KEY,
    name        TEXT        NOT NULL,
    kind        TEXT        NOT NULL CHECK (kind IN ('mcp', 'plugin')),
    source      TEXT        NOT NULL,
    ref         TEXT,
    subdir      TEXT,
    plugin_dir  TEXT,
    servers     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    categories  TEXT[]      NOT NULL DEFAULT '{}',
    auth        TEXT        NOT NULL DEFAULT 'none' CHECK (auth IN ('oauth', 'token', 'none')),
    status      TEXT        NOT NULL DEFAULT 'added'
                CHECK (status IN ('added', 'needs_login', 'ready', 'error', 'disabled')),
    tools       JSONB       NOT NULL DEFAULT '[]'::jsonb,
    skills      JSONB       NOT NULL DEFAULT '[]'::jsonb,
    drift       JSONB       NOT NULL DEFAULT '[]'::jsonb,
    error       TEXT,
    checked_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
