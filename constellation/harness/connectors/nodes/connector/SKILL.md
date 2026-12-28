---
name: connector
description: What a connector node is in the graph, and how it relates to a vendor.
---

# Connector

One account or instance of an outside tool, such as a Notion workspace or a log cluster.

- `props.vendor_id` is the vendor that reaches it. Without one, nothing can be read through it: ask the person.
- `props.subtype` names the product (opensearch, slack, ...), `props.category` what it is for, `props.account`
  which account, `props.endpoint_ref` the environment variable that pointed at it.
- What is specific to one application lives on the edge, in its connection info, not on the node.
