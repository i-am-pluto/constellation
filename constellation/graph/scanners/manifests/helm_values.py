"""Without a helm binary: merge a chart's values files and synthesize the resources they describe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from constellation.graph.scanners.manifests.yaml_documents import load_map


def _deep_update(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _deep_update(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def merged_values(value_paths: list[Path]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for p in value_paths:
        values = _deep_update(values, load_map(p))
    return values


def _env_list(v: Any) -> list[dict[str, Any]]:
    if isinstance(v, dict):
        return [{"name": k, "value": x} for k, x in v.items() if isinstance(x, (str, int, float))]
    if isinstance(v, list):
        return [e for e in v if isinstance(e, dict) and "name" in e]
    return []


def _image_ref(img: Any) -> str:
    if not isinstance(img, dict):
        return str(img) if img else ""
    image = str(img.get("repository", ""))
    if img.get("tag"):
        image += f":{img['tag']}"
    return image


def _deployment(name: str, labels: dict[str, str], values: dict[str, Any]) -> dict[str, Any]:
    image = _image_ref(values.get("image"))
    container: dict[str, Any] = {"name": name, "env": _env_list(values.get("env")) + _env_list(values.get("extraEnv"))}
    if image:
        container["image"] = image
    meta: dict[str, Any] = {"name": name, "labels": labels}
    if values.get("namespace"):
        meta["namespace"] = str(values["namespace"])
    spec: dict[str, Any] = {"template": {"metadata": {"labels": labels}, "spec": {"containers": [container]}}}
    rep = values.get("replicaCount", values.get("replicas"))
    if isinstance(rep, int):
        spec["replicas"] = rep
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": meta, "spec": spec}


def _ingress_and_service(name: str, labels: dict[str, str], namespace: str | None, hosts: list[Any]
                         ) -> list[dict[str, Any]]:
    ingress = {
        "apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"rules": [{"host": h, "http": {"paths": [{"backend": {"service": {"name": name}}}]}}
                           for h in hosts if isinstance(h, str)]},
    }
    service = {"apiVersion": "v1", "kind": "Service", "metadata": {"name": name}, "spec": {"selector": labels}}
    return [ingress, service]


def synthesize(chart_name: str, values: dict[str, Any]) -> list[dict[str, Any]]:
    name = str(values.get("fullnameOverride") or values.get("nameOverride") or chart_name)
    labels = {"app.kubernetes.io/name": name}
    out = [_deployment(name, labels, values)]
    ing = values.get("ingress")
    if isinstance(ing, dict) and ing.get("enabled", True) and ing.get("hosts"):
        hosts = [h.get("host") if isinstance(h, dict) else h for h in ing["hosts"]]
        out += _ingress_and_service(name, labels, out[0]["metadata"].get("namespace"), hosts)
    return out
