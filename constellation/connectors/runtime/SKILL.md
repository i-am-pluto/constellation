---
name: runtime
description: How to inspect where an application runs (Kubernetes and similar) without changing anything.
---

# Runtime

You reach this through an `observed_in` edge. The edge's **connection info** names the cluster, namespace,
labels or workload names of this application.

## How to work
1. Look, never touch: list workloads and pods, read recent events, then logs of the failing container.
2. Warnings in events (BackOff, OOMKilled, FailedScheduling) usually explain more than logs.
3. Keep log tails short and use `--previous` for crashed containers.
4. Secrets are never readable here, by design.
