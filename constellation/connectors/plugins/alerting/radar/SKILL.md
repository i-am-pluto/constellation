# Radar (alerting subtype)

Guidance, not a fence: `raw(body)` posts any body to Radar's alert search; use it whenever the typed
helpers do not cover the question. Radar aggregates alerts from several sources (for example Datadog
monitors), so it is the single alert-state source for an app.

## Auth (Kerberos, the caller's own ticket)
- Run `kinit` first. The plugin shells out to `curl --negotiate -u :` and uses whatever ticket is in
  the cache; it never reads, prints or stores it. `klist -s` is checked first.
- No ticket or an expired one raises `radar needs a Kerberos ticket: run kinit` (also on HTTP 401).
- Containers cannot read the host KCM cache: export a FILE cache (`kinit -c /path/ccache`), mount it
  read-only and set `KRB5CCNAME=FILE:/path/ccache`. The container image needs curl built with
  GSS-Negotiate plus the Kerberos client (`krb5-user`/`krb5-workstation`, which also provides `klist`)
  and a `krb5.conf` for the realm.
- Base URL: env var named by `endpoint_ref` (optional), default `https://radar.ia55.net`.

## Edge scope
`app` (required, `^[a-z0-9][a-z0-9._-]{1,80}$`, rejected otherwise), `pods` and `stabilities`
(optional, list or comma string). They map to `targetInfo` of the search body.

## Methods
- `poll(scope, since)` - POST `/api/alert/search` for the app, `since` (UTC) to now, default 7 days.
  Returns dicts: `alert_source, alert_id, severity, alarm_state, current_state, alert_class, summary,
  app, stability, pod, on_call_group, on_call_sub_group, generated_at, resolved_at` (ISO UTC).
- `oncall(scope)` - distinct on-call group/sub-group seen on the app's recent alerts. There is no
  roster in the data; assignee ids are deliberately not returned.
- `routing(scope)` - raises `NotSupported` (no routing endpoint recorded).
- `raw(body)` - dict or JSON string posted as the search body; the parsed, scrubbed response.
- `verify()` - checks a ticket exists (no network call).
- `receive` - not supported (Radar is pull only).

## Pitfalls
- Response dates are arrays `[y, m, d, h, mi, s(, nanos)]`; zone is not stated, treated as UTC.
- Bodies can contain raw control bytes; the plugin strips them before parsing.
- `pageSize` is 200 and only page 1 is read; `hasMoreResults` in the raw response says if more exist.
- `targetPod` is often null or empty; stability is upper case (`UAT`, `PROD`).
- `success:false` raises with the (scrubbed) status message.
- To forward alerts to chat, follow the `routes_to` edge to a Communication connector.
- `scripts/poll_alerts.py` is an optional helper that dumps alerts as JSON.
