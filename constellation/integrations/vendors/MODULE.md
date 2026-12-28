# integrations.vendors

The tools you have added: their MCP servers, logins and which actions only read. `local_server` is the bundled MCP server, run as `python -m constellation.integrations.vendors.local_server` (never imported by other modules).

**Edit this when you** change adding, checking, logging in to or calling a tool.
**Start at** `models.py`, then `service.py` and `client.py`.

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
- `integrations.connectors`: `catalog.CATALOG`, `catalog.catalog_entry`
- `shared`: `config.child_env`, `config.data_dir`, `redaction.scrub`, `redaction.scrub_obj`, `safe_files.files`, `safe_files.inside`

## Owns
- route `/api/vendors*`, `/oauth/callback`, `/oauth/client-metadata.json`, `GET /vendors*`
- table `vendors`, `vendor_tokens`
- files `<data dir>/vendors/` (plugin copies)
- env `CONSTELLATION_SECRET_KEY`, `CONSTELLATION_PUBLIC_URL`, `CONSTELLATION_OAUTH_CIMD`, `DATABASE_URL`
- env (local server) `DOCS_ROOT`, `CONTEXT_ROOT`, `CONTEXT_PULL`, `KUBE_CONTEXT`, `OPENSEARCH_URL`, `OPENSEARCH_AUTHORIZATION`, `WEBHOOK_URL`
