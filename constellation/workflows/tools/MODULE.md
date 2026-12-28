# workflows.tools

The tools the agent can call in Constellation (search the graph, propose a change), served at `/mcp`, and what one run may use. `scripted.py` is a model-free harness for tests and demos.

**Edit this when you** add a tool, or change what a run is allowed to call.
**Start at** `catalog.py`, then `graph_tools.py` and `assembly.py`.

## Exposes
- `assembly.run_assembly` — everything one run may use: servers, skill folders, tool permissions, prompt index
- `catalog.CONSTELLATION_SERVER` — the server name of Constellation's own tools in a run
- `catalog.call_summary` — one redacted line of what a tool was asked
- `catalog.short_tool_name` — the short name of a tool
- `dependencies.get_base_url` — the address the harness calls /mcp on
- `dependencies.get_run_tokens` — dependency: the run tokens
- `models.RunContext` — who is calling a tool
- `models.ToolServices` — the services tools work with
- `run_tokens.RunTokens` — short-lived per-run tokens
- `server.mount_tools` — serve the tools at /mcp
- `server.run_access` — a token and MCP server entry for one run

## Uses
- `workflows.questions`: `models.QuestionStatus`
- `graph.links`: `service.KINDS`, `service.neighbour_apps`, `service.outbound_calls`
- `graph.model`: `models.Edge`, `models.Node`, `models.NodeType`, `models.SOURCE_RE`, `queries.low_confidence`
- `integrations.connectors`: `assembly.STATUS_HELP`, `assembly.connections_for`, `assembly.server_key`, `assembly.skill_stack`, `catalog.CATALOG`, `catalog.catalog_entry`, `catalog.category_skill`, `catalog.node_skill`, `models.ConnectorRef`
- `integrations.directories`: `service.CATALOG_ID`, `service.CATEGORY`, `service.check_location`, `service.existing`, `service.node_id`, `service.visible_to`
- `agent.harness`: `models.Readiness`, `models.RunEvent`, `models.RunRequest`, `models.RunResult`, `models.ToolRef`, `ports.EventCallback`
- `integrations.vendors`: `client.mark_needs_login`, `client.server_config`, `exceptions.LoginExpired`, `exceptions.SecretKeyMissing`, `exceptions.VendorNotFound`, `models.Vendor`, `oauth.public_url`, `service.slug`, `store.VendorStore`
- `shared`: `redaction.scrub`, `redaction.scrub_obj`, `safe_files.files`, `safe_files.inside`

## Owns
- env `CONSTELLATION_INTERNAL_URL`
- route `/mcp`
- env `CONSTELLATION_REPOS_ROOT`
