"""One unit of Kubernetes manifests, the workloads in it, and the confidence of what was parsed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

CONF_PARSED = 0.95  # plain YAML / kustomize / helm template output
CONF_VALUES_ONLY = 0.75  # helm values-only fallback


@dataclass
class Unit:
    kind: str  # k8s | kustomize | helm-template | helm-values
    env: str
    resources: list[dict[str, Any]]
    files: set[str]  # repo-relative files this unit was built from
    confidence: float
    ref: str  # primary path (file or directory)


@dataclass(frozen=True)
class Workload:
    resource: dict[str, Any]
    app: str
    key: str  # deployment key: <app>[/<component or name>]@<env>
