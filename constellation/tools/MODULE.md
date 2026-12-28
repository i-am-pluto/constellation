# tools

The MCP tools agents call, the per-run tokens, and what one run may use. `scripted` is a model-free runtime for tests and demos.

## Exposes
- `assembly.run_assembly` — everything one run may use: servers, plugin folders, tool permissions, prompt index
- `catalog.CONSTELLATION_SERVER_PREFIX` — how the harness names Constellation's own tools
- `catalog.call_summary` — one redacted line of what a tool was asked
- `catalog.short_tool_name` — a tool name without the MCP prefix
- `run_tokens.RunContext` — who is calling a tool
- `run_tokens.RunTokens` — short-lived per-run tokens
- `server.ToolServices` — the services tools work with
- `server.mount_tools` — serve the tools at /mcp
- `server.run_access` — a token and MCP server entry for one run

## Uses
- `connectors`: `assembly.ConnectorRef`, `assembly.STATUS_HELP`, `assembly.connections_for`, `assembly.server_key`, `assembly.skill_stack`, `catalog.CATALOG`, `catalog.catalog_entry`, `catalog.category_skill`, `catalog.node_skill`
- `directories`: `CATALOG_ID`, `CATEGORY`, `check_location`, `existing`, `node_id`, `visible_to`
- `graph`: `models.Edge`, `models.Node`, `models.NodeType`, `models.SOURCE_RE`, `queries.low_confidence`
- `harness`: `base.EventCallback`, `base.Readiness`, `base.RunEvent`, `base.RunRequest`, `base.RunResult`
- `links`: `KINDS`, `neighbour_apps`, `outbound_calls`
- `questions`: `models.QuestionStatus`
- `redaction`: `scrub`, `scrub_obj`
- `safe_files`: `files`, `inside`
- `vendors`: `client.LoginExpired`, `client.mark_needs_login`, `client.server_config`, `models.Vendor`, `secrets.SecretKeyMissing`, `service.slug`, `store.VendorNotFound`, `store.VendorStore`

## Owns
- route `/mcp`
- env `CONSTELLATION_REPOS_ROOT`
