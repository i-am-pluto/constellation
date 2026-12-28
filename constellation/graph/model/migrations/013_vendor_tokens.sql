-- Vendor logins, one row per vendor MCP server. Everything secret is in `ciphertext` (Fernet, see
-- vendors/secrets.py): {"token": {...OAuthToken or static token...}, "client": {...registered OAuth client...}}.
CREATE TABLE IF NOT EXISTS vendor_tokens (
    vendor_id       TEXT        NOT NULL REFERENCES vendors (id) ON DELETE CASCADE,
    server          TEXT        NOT NULL,
    kind            TEXT        NOT NULL CHECK (kind IN ('oauth', 'static')),
    ciphertext      BYTEA       NOT NULL,
    token_endpoint  TEXT,        -- where to refresh an OAuth token without the full flow
    resource        TEXT,        -- RFC 8707 resource the token is for
    header          TEXT,        -- static tokens: header name (default Authorization: Bearer)
    env_var         TEXT,        -- static tokens for stdio servers: passed in this environment variable
    expires_at      TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (vendor_id, server)
);
