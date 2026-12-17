"""kubectl plugin: read-only cluster observability via the kubectl CLI.

Auth/transport only. The kube context comes from the env var named by ``endpoint_ref``; an optional
AWS profile from ``<endpoint_ref>_PROFILE``. The namespace comes from the edge scope.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Callable, ClassVar

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.kubernetes_observability.interface import KubernetesObservability
from constellation.connectors.scrub import scrub

READ_ONLY_VERBS = frozenset({"get", "describe", "logs", "top", "events"})
# Flags that would change credentials/cluster targeting; auth comes from the endpoint_ref only.
BLOCKED_FLAGS = ("--token", "--kubeconfig", "--context", "--cluster", "--user", "--username",
                 "--password", "--as", "--as-group", "--client-key", "--client-certificate")
BLOCKED_KINDS = frozenset({"secret", "secrets"})  # never surface credentials

Runner = Callable[[list[str], dict[str, str]], "tuple[int, str, str]"]


class KubectlError(RuntimeError):
    pass


class ReadOnlyViolation(ValueError):
    pass


def _default_runner(argv: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def check_read_only(args: list[str]) -> None:
    """Raise ReadOnlyViolation unless args are a read-only kubectl invocation."""
    if not args or args[0] not in READ_ONLY_VERBS:
        raise ReadOnlyViolation(f"only read-only verbs allowed {sorted(READ_ONLY_VERBS)}; got {args[:1]}")
    for a in args[1:]:
        flag = a.split("=", 1)[0]
        if flag in BLOCKED_FLAGS:
            raise ReadOnlyViolation(f"flag {flag} not allowed; auth/context come from the connector")
        if args[0] in ("get", "describe"):
            for kind in a.lower().split(","):
                if kind.split("/", 1)[0] in BLOCKED_KINDS:
                    raise ReadOnlyViolation("secrets are not readable through this connector")


class KubectlPlugin(SubtypePlugin, KubernetesObservability):
    category: ClassVar[str] = "kubernetes_observability"
    subtype: ClassVar[str] = "kubectl"
    config_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"endpoint_ref": {"type": "string",
                                        "description": "Env var NAME holding the kube context; optional <NAME>_PROFILE holds the AWS profile."}},
        "required": ["endpoint_ref"],
    }

    def __init__(self, endpoint_ref: str, runner: Runner | None = None) -> None:
        super().__init__(endpoint_ref)
        self._runner = runner or _default_runner

    # -- transport ---------------------------------------------------------------------------
    def _base(self) -> tuple[list[str], dict[str, str]]:
        env = dict(os.environ)
        argv = ["kubectl"]
        ctx = os.environ.get(self.endpoint_ref)
        if ctx:
            argv += ["--context", ctx]
        profile = os.environ.get(f"{self.endpoint_ref}_PROFILE")
        if profile:
            env["AWS_PROFILE"] = profile
        return argv, env

    def _run(self, args: list[str]) -> str:
        check_read_only(args)
        argv, env = self._base()
        rc, out, err = self._runner(argv + args, env)
        if rc != 0:
            raise KubectlError(scrub(err.strip())[:500])
        return scrub(out)

    @staticmethod
    def _ns(scope: Scope) -> list[str]:
        ns = scope.get("namespace")
        return ["-n", str(ns)] if ns else []

    # -- plugin API --------------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        try:
            out = self._run(["get", "namespaces", "--request-timeout=10s", "-o", "name", "--limit=1"])
            return {"ok": True, "detail": out.strip()}
        except Exception as exc:  # report, never raise, from verify
            return {"ok": False, "detail": scrub(str(exc))[:300]}

    def get(self, scope: Scope, kind: str, name: str | None = None) -> list[dict[str, Any]]:
        args = ["get", kind] + ([name] if name else []) + self._ns(scope) + ["-o", "json"]
        data = json.loads(self._run(args))
        return list(data["items"]) if "items" in data else [data]

    def logs(self, scope: Scope, pod: str, tail: int = 200) -> str:
        return self._run(["logs", pod, f"--tail={tail}"] + self._ns(scope))

    def events(self, scope: Scope, limit: int = 100) -> list[dict[str, Any]]:
        items = self.get(scope, "events")
        items.sort(key=lambda e: e.get("lastTimestamp") or e.get("eventTime") or "")
        return items[-limit:]

    def raw(self, args: list[str]) -> Any:
        """Any read-only kubectl command (get, describe, logs, top, events); output text, scrubbed."""
        return self._run(list(args))
