---
name: kubernetes
description: Using the kubectl tools (kubectl_get, kubectl_logs, kubectl_events, kubectl_describe, kubectl_run).
---

# Kubernetes tools

Read-only. The cluster comes from the vendor settings (`KUBE_CONTEXT`, and `AWS_PROFILE` for EKS); take the
namespace and labels from the edge's connection info and pass them as arguments.

- `kubectl_get(kind, namespace, name?)` returns JSON items; `kubectl_events(namespace, limit)` oldest to newest.
- `kubectl_logs(pod, namespace, tail)`; for crashed containers use `kubectl_run(["logs", pod, "--previous", "-n", ns])`.
- `kubectl_run(args)` runs any read-only command (`get`, `describe`, `logs`, `top`, `events`), verb first,
  without the word kubectl, e.g. `["get", "pods", "-n", "ns", "-l", "app=x", "-o", "wide"]`. Pass `-n` yourself.
- Flags that change the cluster or credentials (`--context`, `--token`, `--as`) and reading secrets are refused.
- `kubectl_check()` failing usually means an expired cloud login or a wrong context: tell the person.
