# Category skill: cost_observability

Read what an application costs from a cost or BI tool (dashboards, billing exports).

## Interface
- `cost(scope, since, until, group_by)`: default-path helper. Returns `{rows, total, ...}` for the application, filtered by the scope on the Application->Connector edge (dashboard id, filter column and value).
- `metrics(scope)`: optional. What the source can report for this scope (charts, columns, metrics). Use it to discover before querying.
- `raw_query(body)`: full capability. Send any native query the tool accepts. Helpers are shortcuts, not limits.

## How to work
1. Read the edge scope first: it holds the dashboard id and the filter that selects this application. Never put scope or secrets on the Connector node.
2. Start with `metrics` if unsure what is available, then `cost` for the period. Fall back to `raw_query` when the helper does not fit.
3. State the period, currency and filter used next to every number. Cost data is often delayed by a day or more; say so when `until` is today.
4. Compare like with like (same period length, same grouping) before calling something a spike.
5. Report per-application totals and counts only. Do not copy raw billing exports, account ids or credentials into the graph or into chat.
6. If the filter returns no rows, check the filter value spelling and the period before concluding the cost is zero.

Skills guide; they do not restrict which queries you run.
