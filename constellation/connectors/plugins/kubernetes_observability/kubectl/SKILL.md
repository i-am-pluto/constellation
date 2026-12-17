# kubectl (subtype skill)

Guidance, not a fence: the typed methods are the default path; `raw(args)` runs any read-only kubectl command.

## Auth
- The connector's `endpoint_ref` is the NAME of an env var whose value is the kube context.
- Optional env var `<endpoint_ref>_PROFILE` sets `AWS_PROFILE` for EKS token refresh (e.g. a read-only developer profile).
- kubectl must be on PATH. Credentials never go in arguments; `--token`, `--kubeconfig`, `--context`, `--as*` flags are rejected.
- `verify()` runs a cheap `get namespaces`; a failure message usually means expired AWS SSO login or wrong context.

## Methods
- `get(scope, kind, name=None)`: `kubectl get <kind> -n <ns> -o json`, returns the items list.
- `pods(scope)`, `events(scope, limit)` (sorted oldest to newest, last `limit`), `logs(scope, pod, tail)`, `describe(scope, kind, name)`.
- `raw(args)`: e.g. `["get", "pods", "-n", "ns", "-l", "app=x", "-o", "wide"]`, `["logs", "pod", "--previous", "-n", "ns"]`, `["top", "pod", "-n", "ns"]`, `["get", "events", "--field-selector", "type=Warning", "-n", "ns"]`. Args exclude the `kubectl` word; the verb must come first.

## Pitfalls
- Namespace is added automatically only by typed methods; with `raw` pass `-n` yourself.
- Multi-container pods: add `-c <container>` (raw) or logs default to the first/default container.
- `get secret(s)` is blocked by design.
- Large logs: keep `--tail` modest, add `--since=1h`; `--previous` for crashed containers.
- Output is scrubbed (tokens, emails, long numbers), so IDs may appear as `[REDACTED:...]`.

## Scripts
None yet. Put helper scripts under `scripts/` next to this file if recurring multi-step queries emerge.
