"""kubectl, read-only. The cluster comes from KUBE_CONTEXT (and AWS_PROFILE for EKS) in the environment."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

from constellation.shared.redaction import scrub
from constellation.integrations.vendors.local_server.exceptions import KubectlError, ReadOnlyViolation

READ_ONLY_VERBS = frozenset({"get", "describe", "logs", "top", "events"})
# Flags that would change credentials or the target cluster; those come from the vendor's settings only.
BLOCKED_FLAGS = ("--token", "--kubeconfig", "--context", "--cluster", "--user", "--username",
                 "--password", "--as", "--as-group", "--client-key", "--client-certificate",
                 "--server", "-s", "--insecure-skip-tls-verify", "--certificate-authority", "--tls-server-name",
                 "--raw")  # --raw reads any API path, secrets included
BLOCKED_KINDS = frozenset({"secret", "secrets"})  # never surface credentials


def run_command(argv: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout, done.stderr


def check_read_only(args: list[str]) -> None:
    if not args or args[0] not in READ_ONLY_VERBS:
        raise ReadOnlyViolation(f"only read-only verbs are allowed {sorted(READ_ONLY_VERBS)}; got {args[:1]}")
    for arg in args[1:]:
        flag = arg.split("=", 1)[0]
        if flag in BLOCKED_FLAGS or (arg.startswith("-s") and not arg.startswith("--")):
            raise ReadOnlyViolation(f"flag {flag} is not allowed; the cluster comes from the vendor settings")
        if args[0] in ("get", "describe"):
            for kind in arg.lower().split(","):  # "secret", "secrets/x", "secret.v1", "Secrets.v1/x"
                if kind.split("/", 1)[0].split(".", 1)[0] in BLOCKED_KINDS:
                    raise ReadOnlyViolation("secrets are not readable through this tool")


def run(args: list[str]) -> str:
    """Any read-only kubectl command; output scrubbed."""
    args = [str(a) for a in args]
    check_read_only(args)
    argv = ["kubectl"]
    if os.environ.get("KUBE_CONTEXT"):
        argv += ["--context", os.environ["KUBE_CONTEXT"]]
    code, out, err = run_command(argv + args, dict(os.environ))
    if code != 0:
        raise KubectlError(scrub(err.strip())[:500])
    return scrub(out)


def _namespace(namespace: str | None) -> list[str]:
    return ["-n", namespace] if namespace else []


def check() -> dict[str, Any]:
    try:
        return {"ok": True, "detail": run(["get", "namespaces", "--request-timeout=10s", "-o", "name",
                                           "--limit=1"]).strip()}
    except Exception as exc:  # a check reports, it never raises
        return {"ok": False, "detail": scrub(str(exc))[:300]}


def get(kind: str, namespace: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
    data = json.loads(run(["get", kind] + ([name] if name else []) + _namespace(namespace) + ["-o", "json"]))
    return list(data["items"]) if "items" in data else [data]


def describe(kind: str, name: str, namespace: str | None = None) -> str:
    return run(["describe", kind, name] + _namespace(namespace))


def logs(pod: str, namespace: str | None = None, tail: int = 200) -> str:
    return run(["logs", pod, f"--tail={int(tail)}"] + _namespace(namespace))


def events(namespace: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    items = get("events", namespace=namespace)
    items.sort(key=lambda e: e.get("lastTimestamp") or e.get("eventTime") or "")
    return items[-limit:]
