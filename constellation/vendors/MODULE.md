# vendors

Added vendors: MCP servers and plugins, their logins and tools. `local_server` is the bundled MCP server,
run as `python -m constellation.vendors.local_server` (never imported by other modules).

## Exposes
- `client.call_tool` — call one vendor tool
- `client.mark_needs_login` — flag a vendor for a new login
- `client.server_config` — a server config with its login applied
- `dependencies.get_vendor_store` — dependency: the vendor store
- `exceptions.LoginExpired` — error: the stored login no longer works
- `exceptions.SecretKeyMissing` — error: no encryption key is set
- `exceptions.VendorNotFound` — error: no such vendor
- `models.Vendor` — an added vendor
- `oauth.public_url` — the URL vendors redirect back to
- `oauth_routes.router` — the /oauth callback routes
- `pages.router` — HTML pages
- `routes.router` — JSON API routes
- `service.add` — add a vendor
- `service.slug` — the vendor id for a name
- `store.VendorStore` — vendors in Postgres

## Uses
- `config`: `child_env`, `data_dir`
- `connectors`: `catalog.CATALOG`, `catalog.catalog_entry`
- `redaction`: `scrub`, `scrub_obj`
- `safe_files`: `files`, `inside`

## Owns
- route `/api/vendors*`, `/oauth/callback`, `/oauth/client-metadata.json`, `GET /vendors*`
- table `vendors`, `vendor_tokens`
- files `<data dir>/vendors/` (plugin copies)
- env `CONSTELLATION_SECRET_KEY`, `CONSTELLATION_PUBLIC_URL`, `CONSTELLATION_OAUTH_CIMD`, `DATABASE_URL`
- env (local server) `DOCS_ROOT`, `CONTEXT_ROOT`, `CONTEXT_PULL`, `KUBE_CONTEXT`, `OPENSEARCH_URL`, `OPENSEARCH_AUTHORIZATION`, `WEBHOOK_URL`
