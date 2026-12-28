"""What a kustomization changes on every resource: namespace, names, labels and images."""

from __future__ import annotations

from typing import Any

CLUSTER_SCOPED = {"Namespace", "ClusterRole", "ClusterRoleBinding", "CustomResourceDefinition", "StorageClass"}


def apply_transforms(data: dict[str, Any], resources: list[dict[str, Any]]) -> None:
    ns = data.get("namespace")
    prefix, suffix = data.get("namePrefix") or "", data.get("nameSuffix") or ""
    labels = _common_labels(data)
    renamed: dict[str, str] = {}
    for res in resources:
        meta = res.setdefault("metadata", {})
        if ns and res.get("kind") not in CLUSTER_SCOPED:
            meta["namespace"] = ns
        _rename(res, meta, prefix, suffix, renamed)
        if labels:
            _add_labels(res, meta, labels)
    if renamed:
        _rename_ingress_backends(resources, renamed)
    _replace_images(data, resources)


def _common_labels(data: dict[str, Any]) -> dict[str, Any]:
    labels = dict(data.get("commonLabels") or {})
    for entry in data.get("labels") or []:
        if isinstance(entry, dict):
            labels.update(entry.get("pairs") or {})
    return labels


def _rename(res: dict[str, Any], meta: dict[str, Any], prefix: str, suffix: str,
            renamed_services: dict[str, str]) -> None:
    if (prefix or suffix) and meta.get("name"):
        new = f"{prefix}{meta['name']}{suffix}"
        if res.get("kind") == "Service":
            renamed_services[meta["name"]] = new
        meta["name"] = new


def _add_labels(res: dict[str, Any], meta: dict[str, Any], labels: dict[str, Any]) -> None:
    meta["labels"] = {**(meta.get("labels") or {}), **labels}
    tmpl = ((res.get("spec") or {}).get("template")) or (
        (((res.get("spec") or {}).get("jobTemplate") or {}).get("spec") or {}).get("template")
    )
    if isinstance(tmpl, dict):
        tm = tmpl.setdefault("metadata", {})
        tm["labels"] = {**(tm.get("labels") or {}), **labels}


def _rename_ingress_backends(resources: list[dict[str, Any]], renamed_services: dict[str, str]) -> None:
    for res in resources:
        if res.get("kind") != "Ingress":
            continue
        for rule in (res.get("spec") or {}).get("rules") or []:
            for path in ((rule.get("http") or {}).get("paths") or []):
                svc = ((path.get("backend") or {}).get("service")) or {}
                if svc.get("name") in renamed_services:
                    svc["name"] = renamed_services[svc["name"]]


def _pod_spec(res: dict[str, Any]) -> dict[str, Any] | None:
    spec = res.get("spec") or {}
    if res.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec")) or {}
    tmpl = spec.get("template")
    return (tmpl or {}).get("spec") if isinstance(tmpl, dict) else None


def _replace_images(data: dict[str, Any], resources: list[dict[str, Any]]) -> None:
    for img in data.get("images") or []:
        if not isinstance(img, dict) or "name" not in img:
            continue
        for res in resources:
            pod = _pod_spec(res) or {}
            for c in (pod.get("containers") or []) + (pod.get("initContainers") or []):
                _replace_image(c, img)


def _replace_image(container: dict[str, Any], img: dict[str, Any]) -> None:
    cur = str(container.get("image", ""))
    base = cur.rsplit(":", 1)[0] if ":" in cur.rsplit("/", 1)[-1] else cur
    if base == img["name"]:
        container["image"] = f"{img.get('newName', base)}:{img['newTag']}" if img.get("newTag") else img.get(
            "newName", base
        )
