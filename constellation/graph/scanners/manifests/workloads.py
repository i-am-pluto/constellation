"""The workloads of a unit and what its Services and Ingresses say about each of them."""

from __future__ import annotations

from typing import Any

from constellation.graph.scanners.manifests.models import Unit, Workload

WORKLOAD_KINDS = {"Deployment", "StatefulSet", "CronJob"}


def pod_template(res: dict[str, Any]) -> dict[str, Any]:
    spec = res.get("spec") or {}
    if res.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec")) or {}
    t = spec.get("template")
    return t if isinstance(t, dict) else {}


def workload_labels(workload: dict[str, Any], template: dict[str, Any]) -> dict[str, Any]:
    return {**((workload.get("metadata") or {}).get("labels") or {}),
            **((template.get("metadata") or {}).get("labels") or {})}


def workload_name(workload: dict[str, Any]) -> str:
    return str((workload.get("metadata") or {}).get("name", ""))


def plan_workloads(unit: Unit) -> list[Workload]:
    """Each workload with its application and deployment key. Workloads that would share a key are
    told apart by their names."""
    planned: list[Workload] = []
    keys_seen: dict[str, int] = {}
    for w in unit.resources:
        if w.get("kind") not in WORKLOAD_KINDS:
            continue
        labels = workload_labels(w, pod_template(w))
        app = str(labels.get("app.kubernetes.io/name") or labels.get("app") or workload_name(w)).lower()
        if not app:
            continue
        comp = labels.get("app.kubernetes.io/component")
        key = f"{app}/{str(comp).lower()}@{unit.env}" if comp else f"{app}@{unit.env}"
        keys_seen[key] = keys_seen.get(key, 0) + 1
        planned.append(Workload(w, app, key))
    return [
        Workload(p.resource, p.app, f"{p.key.rsplit('@', 1)[0]}/{workload_name(p.resource).lower()}@{unit.env}")
        if keys_seen[p.key] > 1 else p
        for p in planned
    ]


def _selector_match(selector: dict[str, Any], labels: dict[str, Any]) -> bool:
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())


def matching_services(services: list[dict[str, Any]], labels: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in services if _selector_match(((s.get("spec") or {}).get("selector")) or {}, labels)]


def ingress_hosts(ingresses: list[dict[str, Any]], services: list[dict[str, Any]]) -> set[str]:
    """Hosts of the ingress rules that lead to one of these services."""
    names = {(s.get("metadata") or {}).get("name") for s in services}
    hosts: set[str] = set()
    for ing in ingresses:
        for rule in (ing.get("spec") or {}).get("rules") or []:
            for path in ((rule.get("http") or {}).get("paths") or []):
                b = ((path.get("backend") or {}).get("service") or {}).get("name")
                if b in names and rule.get("host"):
                    hosts.add(str(rule["host"]))
    return hosts


def _service_summary(service: dict[str, Any]) -> dict[str, Any]:
    ports = (service.get("spec") or {}).get("ports") or []
    return {"name": (service.get("metadata") or {}).get("name"),
            "ports": sorted({p.get("port") for p in ports if isinstance(p.get("port"), int)})}


def deployment_props(unit: Unit, workload: dict[str, Any], containers: list[dict[str, Any]],
                     services: list[dict[str, Any]], hosts: set[str]) -> dict[str, Any]:
    images = sorted({str(c.get("image")) for c in containers if c.get("image")})
    props: dict[str, Any] = {
        "env": unit.env, "workload_kind": workload["kind"], "workload_name": workload_name(workload),
        "namespace": (workload.get("metadata") or {}).get("namespace"), "images": images, "render": unit.kind,
        "manifest_path": unit.ref,
    }
    rep = (workload.get("spec") or {}).get("replicas")
    if isinstance(rep, int):
        props["replicas"] = rep
    if services:
        props["services"] = sorted((_service_summary(s) for s in services), key=lambda d: str(d["name"]))
    if hosts:
        props["ingress_hosts"] = sorted(hosts)
    return props
