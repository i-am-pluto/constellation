# Model access

Constellation runs its agent through one of two harness modes, chosen with `CONSTELLATION_HARNESS`.

## claude-code (default)

The agent runs in the `claude` CLI (Claude Code) installed on the host, with that CLI's own login.
Check it with `claude auth status`; log in with `claude auth login`. Set `CONSTELLATION_CLAUDE_BIN` if the
binary is not on `PATH`. Constellation never reads Claude Code's credential files: the CLI uses its own login.

Each run is isolated from your personal Claude Code setup: no user settings, hooks, memory or MCP servers
are loaded, the built-in file and shell tools are switched off, and only Constellation's tools plus the
read tools of the vendors attached to the conversation are allowed.

## claude-sdk

The agent runs through `claude-agent-sdk`. Credentials come from environment variables only, tried in this
order (values are never logged):

1. A gateway: `ANTHROPIC_BASE_URL` plus `ANTHROPIC_AUTH_TOKEN` (any Anthropic-compatible proxy).
2. `ANTHROPIC_API_KEY`.
3. Amazon Bedrock: `CLAUDE_CODE_USE_BEDROCK=1`, `AWS_REGION`, and one of `AWS_ACCESS_KEY_ID` with
   `AWS_SECRET_ACCESS_KEY`, `AWS_PROFILE`, or `AWS_BEARER_TOKEN_BEDROCK`.
4. Google Vertex AI: `CLAUDE_CODE_USE_VERTEX=1`, `ANTHROPIC_VERTEX_PROJECT_ID`, `CLOUD_ML_REGION`.

## Without a model

Scans (layer 1) and gap questions (layer 3) run without any model. The model layer is then reported as
skipped with the message naming what to set.
