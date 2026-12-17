# Communication (category skill)

Use this to notify people or read conversation context. Guidance, not a fence: the plugin's `raw`
method can do anything the tool supports.

## Interface
- `send(scope, message, thread=None)` post a message; `scope` (Application->Connector edge props) names the target (e.g. `channel`).
- `read(scope, since=None, limit=100)` recent messages. Not every tool supports it (write-only tools raise `NotImplementedError`).
- `raw(request)` full-capability escape hatch; request shape is defined by the subtype skill.

## How to do the job
1. Take the target only from edge `scope`; never invent channels or URLs.
2. Reply in a thread when one is given; keep messages short: what happened, why it matters, one link or next step.
3. Never put secrets, credentials, personal data or client investment data in a message. Scrub first.
4. Reading chat is a private source: do it only when the task needs it and the harness allows it; do not copy raw conversations into the graph.
5. On rate limiting (`retry_after`), wait that long once, then report instead of looping.
6. Alerting connectors reach people through a `routes_to` edge into a Communication connector.
