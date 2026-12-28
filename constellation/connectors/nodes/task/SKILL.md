---
name: task
description: What a task node is in the graph, a piece of work on the board.
---

# Task

A piece of work on the board. It `concerns` an application or repository and may be `tracked_in` a tracking
connector.

- `props`: title, status (todo, approved, in_progress, mr_raised, testing, merged, uat, prod, rejected),
  evidence, labels, `external_ref` (its key in the tracker).
- People move tasks on the board; a rejected one is not raised again.
