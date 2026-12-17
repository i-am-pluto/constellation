# Subtype skill: superset (cost_observability)

Cost per application from the infra-reports Apache Superset. This is guidance, not a fence: `raw_query` accepts any chart/data body.

## Auth and endpoint
- `endpoint_ref` is the NAME of an env var holding the base URL. There is no token: the instance allows anonymous read. The plugin GETs `/api/v1/security/csrf_token/` (keeping the cookie jar) and sends the result as `X-CSRFToken` plus a `Referer` on POST `/api/v1/chart/data`.
- `verify()` only checks that the CSRF fetch works (reachability, VPN/TLS).

## Dataset
All charts read one dataset, `cost_ownership_report` (datasource id 1, type `table`). The only summable metric is `SUM(amount)`; the unit is just `amount`, never claim USD.
Columns: `computed_app` (app), `computed_pod` (tenant/pod), `computed_cell` (cluster/cell), `computed_cost_class` (saas, r&d, sales, impl, corpit, finop, legal, shared, bizdev), `computed_service`, `computed_owner`, `from_distribution` ('false' = directly metered, else the shared-cost distribution rule name), `metered_date` (epoch ms, monthly grain). `computed_cost` is text: never sum it.

## Recipes
- `cost(scope, since, until, group_by)`: `since`/`until` are first-of-month dates, `until` exclusive. `scope` keys: `app` (name or list), `pod`, `cell`, `cost_class`, `exclude_distribution`. `group_by` is a comma list of `app,pod,cell,class,service,owner,dist,month`. Returns `{rows:[{<group keys>, amount}], total, unit}`.
- Anything else (other filters, orderings, period comparisons): `raw_query(body)` with the full query object, e.g. `{"datasource": {"id": 1, "type": "table"}, "queries": [...], "result_format": "json", "result_type": "full"}`. Recorded examples are under `tests/connectors/cost_observability/superset/fixtures/real/`.
- For varied queries write a small script in the style of `scripts/dump_cost.py` (build the plugin, call `cost` or `raw_query`); the Chotu-era helper `~/.claude/skills/superset-cost-report/cost_query.py` shows the same query object.

## Pitfalls
- Shared cost: rows with `computed_pod = 'shared'` and `from_distribution != 'false'` are distributed cluster cost. Say whether you used `exclude_distribution`.
- A pod showing `new` in one cell and gone in another is usually a tenant move between cells, not a cost change.
- A partial current month looks like a drop; compare full months.
- Row limit is 10000; check `rowcount` in a raw response.
