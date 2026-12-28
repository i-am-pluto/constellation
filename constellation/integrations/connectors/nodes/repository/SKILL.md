---
name: repository
description: What a repository node is in the graph.
---

# Repository

A source code repository. It `contains` one application, or several when it is a monorepo.

- `props.path` is the checkout on this machine, `props.remote_url` where it came from.
- Read an application's code with `list_code`, `search_code` and `read_code`.
- It may be `owned_by` a party, `hosted_in` a source connector and `tracked_in` a tracking connector.
