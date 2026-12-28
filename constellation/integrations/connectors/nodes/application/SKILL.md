---
name: application
description: What an application node is in the graph and how to work from it.
---

# Application

A service, website or job that someone runs. Most questions start here.

- Around it: `contains` (from its repository), `deployed_as`, `owned_by`, `depends_on`, `called_by`,
  `sends_to`/`receives_from` (interfaces), and edges to connectors (logs, alerts, tracking, comms, docs,
  runtime, cost, database).
- `get_application` shows its neighbours; `list_connections` its tools; `list_gaps` what is still unsure.
- `props.aliases` lists other names scanners and people use for it.
