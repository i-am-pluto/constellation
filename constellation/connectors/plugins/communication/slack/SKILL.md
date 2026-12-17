# Slack (communication subtype)

Guidance, not a fence: `raw` reaches any read-only Slack MCP tool.

- Auth: the remote Slack MCP server (`https://mcp.slack.com/mcp`) with the login Claude Code already holds (credential entry `plugin:slack:slack|...`, read per call, never stored). No token in the graph or env. Expired or missing login raises `Unavailable` ("re-authenticate in Claude Code"); in a container mount the credential file read-only (`CONSTELLATION_MCP_CREDENTIALS`).
- Scope (edge props): `channel` (id like `C0123`, not `#name`), optional `thread` (parent ts).
- Read tools reachable: `slack_read_channel`, `slack_read_thread`, `slack_search_channels`, `slack_search_public`, `slack_search_public_and_private`. Sending uses a separate client allowed only `slack_send_message`.
- `verify()` runs a minimal channel search; never raises, never returns message content.
- `read(scope, since, limit)` -> `slack_read_channel`, or `slack_read_thread` when `scope.thread` is set. Returns `{ts, user, text, thread_ts}` when the server replies with structured messages; otherwise one `{text}` item holding the rendered reply. Private source: harness-gated by PrivacyGate; do not copy raw conversations into the graph.
- `send(scope, text, thread=None, confirm=True)` posts a message and REQUIRES `confirm=True` after explicit user approval; without it `ConfirmationRequired` is raised and nothing is sent. Use the same `thread` for follow-ups. mrkdwn: `*bold*`, `<url|label>`.
- `raw({"tool": "slack_search_public", "args": {"query": "..."}})` for searches and anything else read-only; other tools raise `PermissionError`.
- Check a channel's topic with `slack_search_channels` before posting somewhere new.
- Argument names (`channel_id`, `message_ts`, `message`, `oldest`) follow the Slack MCP tool schemas as understood and were not checked against a live call; if a call is rejected, read the error and adjust via `raw`.
