---
name: deployment
description: What a deployment node is in the graph.
---

# Deployment

One way an application runs: a container, a Kubernetes workload, a CI environment or infrastructure code.
Applications point at it with `deployed_as`.

- `props` say what the scanner read (kind, file path, environment, image, ...); the `deployed_as` edge may
  carry namespace, environment and labels.
- It can have its own connectors (logs, alerts, cost, runtime, database).
- It is what the files declare, not proof that it is running: check the runtime connector for that.
