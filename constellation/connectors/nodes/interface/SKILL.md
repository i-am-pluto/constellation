---
name: interface
description: What an interface node is, how two applications talk.
---

# Interface

How applications talk: an HTTP API, queue, topic, event, shared table or library (`props.kind`). A sender or
caller `sends_to` it; a receiver `receives_from` it.

- The evidence (`path:line`) is on those two edges, `props.evidence`.
- An interface with only one side means the other application is not known yet.
