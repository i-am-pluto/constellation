# agents.tools

The MCP tools agents call, the per-run tokens, and what one run may use. `scripted` is a model-free runtime for tests and demos.

## Exposes
- `assembly.run_assembly` — everything one run may use: servers, plugin folders, tool permissions, prompt index
- `catalog.CONSTELLATION_SERVER_PREFIX` — how the harness names Constellation's own tools
- `catalog.call_summary` — one redacted line of what a tool was asked
- `catalog.short_tool_name` — a tool name without the MCP prefix
- `dependencies.get_base_url` — the address the harness calls /mcp on
- `dependencies.get_run_tokens` — dependency: the run tokens
- `models.RunContext` — who is calling a tool
- `models.ToolServices` — the services tools work with
- `run_tokens.RunTokens` — short-lived per-run tokens
- `server.mount_tools` — serve the tools at /mcp
- `server.run_access` — a token and MCP server entry for one run

## Uses
- `agents.questions`: `models.QuestionStatus`
- `graph.links`: `service.KINDS`, `service.neighbour_apps`, `service.outbound_calls`
- `graph.model`: `models.Edge`, `models.Node`, `models.NodeType`, `models.SOURCE_RE`, `queries.low_confidence`
- `harness.connectors`: `assembly.STATUS_HELP`, `assembly.connections_for`, `assembly.server_key`, `assembly.skill_stack`, `catalog.CATALOG`, `catalog.catalog_entry`, `catalog.category_skill`, `catalog.node_skill`, `models.ConnectorRef`
- `harness.directories`: `service.CATALOG_ID`, `service.CATEGORY`, `service.check_location`, `service.existing`, `service.node_id`, `service.visible_to`
- `harness.runtime`: `models.Readiness`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `ports.EventCallback`
- `harness.vendors`: `client.mark_needs_login`, `client.server_config`, `exceptions.LoginExpired`, `exceptions.SecretKeyMissing`, `exceptions.VendorNotFound`, `models.Vendor`, `oauth.public_url`, `service.slug`, `store.VendorStore`
- `shared`: `redaction.scrub`, `redaction.scrub_obj`, `safe_files.files`, `safe_files.inside`

## Owns
- env `CONSTELLATION_INTERNAL_URL`
- route `/mcp`
- env `CONSTELLATION_REPOS_ROOT`
