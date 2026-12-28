# vendors

Added vendors: MCP servers and plugins, their logins and tools. `local_server` is the bundled MCP server,
run as `python -m constellation.vendors.local_server` (never imported by other modules).

## Exposes
- `bundle.BundleError` — error: not a usable plugin bundle
- `client.LoginExpired` — error: the stored login no longer works
- `client.call_tool` — call one vendor tool
- `client.mark_needs_login` — flag a vendor for a new login
- `client.server_config` — a server config with its login applied
- `models.ToolAccess` — read or write
- `models.Vendor` — an added vendor
- `models.VendorKind` — how a vendor is reached
- `oauth.LoginStateUnknown` — error: unknown OAuth callback
- `oauth.PENDING` — logins in progress
- `oauth.client_metadata_document` — the OAuth client metadata served by the API
- `oauth.finish` — complete an OAuth login
- `oauth.public_url` — the URL vendors redirect back to
- `oauth.start` — begin an OAuth login
- `secrets.SecretKeyMissing` — error: no encryption key is set
- `service.add` — add a vendor
- `service.inspect_with_logins` — re-read its tools
- `service.refetch` — update its plugin copy
- `service.remove_files` — delete its plugin copy
- `service.set_tool_access` — mark a tool read or write
- `service.slug` — the vendor id for a name
- `store.VendorExists` — error: that name is taken
- `store.VendorNotFound` — error: no such vendor
- `store.VendorStore` — vendors in Postgres
- `tokens.StoredLogin` — a saved login
- `tokens.save` — store a login, encrypted

## Uses
- `config`: `child_env`, `data_dir`
- `redaction`: `scrub`, `scrub_obj`
- `safe_files`: `files`, `inside`

## Owns
- table `vendors`, `vendor_tokens`
- files `<data dir>/vendors/` (plugin copies)
- env `CONSTELLATION_SECRET_KEY`, `CONSTELLATION_PUBLIC_URL`, `CONSTELLATION_OAUTH_CIMD`, `DATABASE_URL`
- env (local server) `DOCS_ROOT`, `CONTEXT_ROOT`, `CONTEXT_PULL`, `KUBE_CONTEXT`, `OPENSEARCH_URL`, `OPENSEARCH_AUTHORIZATION`, `WEBHOOK_URL`
