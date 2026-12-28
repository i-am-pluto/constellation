# harness

How we reach the model and outside tools: runtimes, vendors, connectors and directories.

Parts, each with its own `MODULE.md`: `connectors/`, `directories/`, `runtime/`, `vendors/`.

## Exposes
- `connectors.assembly.STATUS_HELP` — what to tell a person for each vendor status that is not ready
- `connectors.assembly.connections_for` — a node's connector edges with their category
- `connectors.assembly.server_key` — the name a vendor's MCP server gets in a run
- `connectors.assembly.skill_stack` — the four layers of one edge, as text: node, category, subtype, connector
- `connectors.catalog.CATALOG` — every subtype a person can add in one step
- `connectors.catalog.catalog_entry` — one catalog entry by id (KeyError when unknown)
- `connectors.catalog.category_skill` — the skill of a category (layer 2)
- `connectors.catalog.node_skill` — the skill of a node type (layer 1); None for custom types
- `connectors.catalog.subtype_names` — the id and aliases of a subtype
- `connectors.models.ConnectorRef` — one edge from a node to a connector or interface
- `directories.routes.router` — JSON API routes
- `directories.service.CATALOG_ID` — the catalog id of the directory connector
- `directories.service.CATEGORY` — the vendor category `directory`
- `directories.service.add` — add or change a context directory
- `directories.service.check_location` — validate a directory URL or folder
- `directories.service.existing` — the directory of a name, or None
- `directories.service.node_id` — the connector node of a directory
- `directories.service.visible_to` — the directories an application may read
- `runtime.dependencies.get_harness_runtime` — dependency: the harness runtime
- `runtime.models.Readiness` — whether a runtime can run, and why not
- `runtime.models.RunEvent` — one streamed event of a run
- `runtime.models.RunRequest` — what one run is given: prompts, servers, tool permissions
- `runtime.models.RunResult` — how a run ended
- `runtime.ports.EventCallback` — the type of a run event listener
- `runtime.ports.HarnessRuntime` — the interface every model runtime implements
- `runtime.select.runtime_from_env` — the runtime named by `CONSTELLATION_HARNESS`
- `runtime.transcripts.PostgresTranscriptSink` — records the transcript of a run
- `runtime.transcripts.list_transcript` — the stored transcript of a run
- `runtime.transcripts.truncate_text` — caps transcript text
- `vendors.client.call_tool` — call one vendor tool
- `vendors.client.mark_needs_login` — flag a vendor for a new login
- `vendors.client.server_config` — a server config with its login applied
- `vendors.exceptions.LoginExpired` — error: the stored login no longer works
- `vendors.exceptions.SecretKeyMissing` — error: no encryption key is set
- `vendors.exceptions.VendorNotFound` — error: no such vendor
- `vendors.models.Vendor` — an added vendor
- `vendors.oauth.public_url` — the URL vendors redirect back to
- `vendors.oauth_routes.router` — the /oauth callback routes
- `vendors.pages.router` — HTML pages
- `vendors.routes.router` — JSON API routes
- `vendors.service.add` — add a vendor
- `vendors.service.slug` — the vendor id for a name
- `vendors.store.VendorStore` — vendors in Postgres
