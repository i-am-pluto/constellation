# Alerting (category skill)

Alert sources and on-call routing. Separate from Communication; an alerting connector may forward
into a Communication connector via a `routes_to` edge.

## Interface
- `poll(scope, since)` - pull alerts for the scope since a time. Prefer pull: not every tool offers webhooks.
- `oncall(scope)` - who is on call. `routing(scope)` - how alerts are routed.
- `receive(payload)` - optional push ingestion; only when `supports_receive` is true, else NotImplementedError.
- Subtypes also expose a raw, full-capability call; use it when the helpers do not fit.

## How to work
1. Read the Application->Connector edge: the routing key (and any app skill) is in `scope`. Never
   look for it on the Connector node.
2. Poll with a `since` cursor (newest alert time seen) and dedupe by alert id.
3. Summarise alerts by severity, service and age; correlate with logs/k8s connectors for the same app.
4. Credentials come from env / secret-ref names only. Never copy tokens, emails of non-company
   users or personal data into the graph or messages.
5. These skills guide; they do not restrict. Use the raw call for anything the helpers miss.
