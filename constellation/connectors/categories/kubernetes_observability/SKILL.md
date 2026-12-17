# kubernetes_observability (category skill)

Read-only view of what is running: pods, events, logs, resource descriptions. Guidance, not a fence:
use `raw(args)` for anything the typed helpers do not cover, as long as it is read-only.

## Scope (from the Application->Connector edge)
- `namespace`: the application's namespace. Always pass it; never sweep all namespaces unless asked.
- Optional `selector` (label selector) to narrow pods.

## How to investigate
1. `pods(scope)`: look for non-Running phases, restarts, Pending/CrashLoopBackOff, recent start times.
2. `events(scope)`: warnings (FailedScheduling, BackOff, OOMKilled, Unhealthy, FailedMount) explain most pod trouble.
3. `describe(scope, "pod", name)`: last state, exit code, probes, node, resource limits.
4. `logs(scope, pod, tail)`: current container; for a restarted container ask `raw(["logs", pod, "--previous", ...])`.
5. `get(scope, "deployments")` and `raw(["top", "pod", ...])` for rollout state and resource pressure.
6. Correlate with logs_search, alerting and cost connectors before concluding.

## Rules
- Read-only verbs only: get, describe, logs, top, events. Mutating verbs are rejected.
- Secrets are never read; output is scrubbed of credentials before it reaches you. Do not paste raw env values into the graph or tasks.
- Cluster/context and credentials come from the connector's `endpoint_ref`, never from arguments.
- Record durable findings (owning deployment, namespace, crash cause) in the graph via the normal question/answer flow, not raw log dumps.
