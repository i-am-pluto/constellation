---
name: orders
aliases: [order-service]
repo: orders
description: Accepts and tracks customer orders
owners: [checkout-team]
docs:
  - title: Orders runbook
    url: https://example.com/orders-runbook
links:
  - to: payments
    via: HTTP POST /v1/charges
    evidence:
      - { repo: orders, path: app.py, line: 11 }
    skills:
      - { do: call, skill: charges-client, when: writing code that calls payments }
      - { do: debug, skill: trace-checkout, when: a charge fails or times out }
connections:
  - role: logs
    kind: http
    connector: opensearch
    info: { index: "orders-*", correlate: trace_id }
    auth: env:OPENSEARCH_TOKEN
    read_only_commands: ["GET /orders-*/_search"]
    skills:
      - { do: query, skill: opensearch-errors, when: searching orders errors }
facts:
  - fact: orders calls payments at POST /v1/charges
    by: agent
    confidence: 0.8
    evidence:
      - { repo: orders, path: app.py, line: 11, text: /v1/charges }
---
# Orders

Keeps the order state machine.
