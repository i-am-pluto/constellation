"""Turn manifests (plain k8s YAML, Kustomize overlays, Helm charts) into lists of k8s resource dicts.

Pure parsing, no cluster. Helm uses `helm template` when a helm binary is available and works offline;
otherwise a values-only synthesis (lower confidence) is used.
"""

from __future__ import annotations

import copy
import posixpath
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CONF_PARSED = 0.95  # plain YAML / kustomize / helm template output
CONF_VALUES_ONLY = 0.75  # helm values-only fallback

ENV_WORDS = {
    "dev", "development", "qa", "test", "uat", "stage", "staging", "preprod", "prod", "production",
}
KUSTOMIZE_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")
CLUSTER_SCOPED = {"Namespace", "ClusterRole", "ClusterRoleBinding", "CustomResourceDefinition", "StorageClass"}

HelmRunner = Callable[[Path, list[Path]], "str | None"]


@dataclass
class Unit:
    kind: str  # k8s | kustomize | helm-template | helm-values
    env: str
    resources: list[dict[str, Any]]
    files: set[str]  # repo-relative files this unit was built from
    confidence: float
    ref: str  # primary path (file or directory)


def _load_docs(path: Path) -> list[dict[str, Any]]:
    try:
        docs = list(yaml.safe_load_all(path.read_text(encoding="utf-8", errors="replace")))
    except yaml.YAMLError:
        return []
    return [d for d in docs if isinstance(d, dict)]


def _load_map(path: Path) -> dict[str, Any]:
    docs = _load_docs(path)
    return docs[0] if docs else {}


def is_resource(d: dict[str, Any]) -> bool:
    return isinstance(d.get("kind"), str) and isinstance(d.get("apiVersion"), str) and isinstance(
        d.get("metadata"), dict
    )


def env_from_parts(parts: list[str]) -> str | None:
    for p in reversed(parts):
        stem = p.rsplit(".", 1)[0] if "." in p else p
        for tok in (stem.lower(), *stem.lower().replace("_", "-").split("-")):
            if tok in ENV_WORDS:
                return tok
    return None


# ------------------------------------------------------------------ plain k8s

def plain_unit(root: Path, rel: str) -> Unit | None:
    res = [d for d in _load_docs(root / rel) if is_resource(d)]
    if not res:
        return None
    env = env_from_parts(rel.split("/")) or "default"
    return Unit("k8s", env, res, {rel}, CONF_PARSED, rel)


# ------------------------------------------------------------------ kustomize

def find_kustomization(root: Path, rel_dir: str) -> str | None:
    for n in KUSTOMIZE_NAMES:
        cand = posixpath.join(rel_dir, n) if rel_dir else n
        if (root / cand).is_file():
            return cand
    return None


def _inside(root: Path, rel: str) -> bool:
    try:
        (root / rel).resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def kustomize_refs(root: Path, rel_dir: str) -> list[str]:
    """Normalised repo-relative targets from resources/bases (local only)."""
    kfile = find_kustomization(root, rel_dir)
    if not kfile:
        return []
    data = _load_map(root / kfile)
    out = []
    for r in list(data.get("resources") or []) + list(data.get("bases") or []):
        if not isinstance(r, str) or "://" in r or r.startswith("git@"):
            continue
        target = posixpath.normpath(posixpath.join(rel_dir, r))
        if not target.startswith("..") and _inside(root, target):
            out.append("" if target == "." else target)
    return out


def _merge(base: Any, patch: Any) -> Any:
    """Strategic-merge-like: dicts merge, lists of named dicts merge by name, others replace."""
    if isinstance(base, dict) and isinstance(patch, dict):
        out = dict(base)
        for k, v in patch.items():
            out[k] = _merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    if isinstance(base, list) and isinstance(patch, list) and all(
        isinstance(x, dict) and "name" in x for x in base + patch
    ):
        out = [copy.deepcopy(x) for x in base]
        index = {x["name"]: i for i, x in enumerate(out)}
        for p in patch:
            if p["name"] in index:
                out[index[p["name"]]] = _merge(out[index[p["name"]]], p)
            else:
                out.append(copy.deepcopy(p))
        return out
    return copy.deepcopy(patch)


def _json_patch(doc: dict[str, Any], ops: list[Any]) -> None:
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in ("add", "replace", "remove"):
            continue
        keys = [k.replace("~1", "/").replace("~0", "~") for k in str(op.get("path", "")).split("/")[1:]]
        if not keys:
            continue
        cur: Any = doc
        try:
            for k in keys[:-1]:
                cur = cur[int(k)] if isinstance(cur, list) else cur[k]
            last = keys[-1]
            if isinstance(cur, list):
                if op["op"] == "remove":
                    del cur[int(last)]
                elif op["op"] == "add":
                    cur.insert(len(cur) if last == "-" else int(last), op.get("value"))
                else:
                    cur[int(last)] = op.get("value")
            elif op["op"] == "remove":
                cur.pop(last, None)
            else:
                cur[last] = op.get("value")
        except (KeyError, IndexError, ValueError, TypeError):
            continue


def _matches(res: dict[str, Any], kind: str | None, name: str | None) -> bool:
    return (kind is None or res.get("kind") == kind) and (
        name is None or (res.get("metadata") or {}).get("name") == name
    )


def _pod_spec(res: dict[str, Any]) -> dict[str, Any] | None:
    spec = res.get("spec") or {}
    if res.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec")) or {}
    tmpl = spec.get("template")
    return (tmpl or {}).get("spec") if isinstance(tmpl, dict) else None


def _apply_patches(root: Path, rel_dir: str, data: dict[str, Any], resources: list[dict[str, Any]],
                   files: set[str]) -> None:
    def read(entry: Any) -> list[Any]:
        if not isinstance(entry, str):
            return []
        if "\n" in entry or ":" in entry.split("\n", 1)[0]:  # inline
            try:
                return list(yaml.safe_load_all(entry))
            except yaml.YAMLError:
                return []
        rel = posixpath.normpath(posixpath.join(rel_dir, entry))
        if not _inside(root, rel) or not (root / rel).is_file():
            return []
        files.add(rel)
        try:
            return list(yaml.safe_load_all((root / rel).read_text(encoding="utf-8", errors="replace")))
        except yaml.YAMLError:
            return []

    jobs: list[tuple[Any, dict[str, Any]]] = []  # (patch doc(s), target selector)
    for e in data.get("patchesStrategicMerge") or []:
        for doc in read(e):
            jobs.append((doc, {}))
    for p in data.get("patches") or []:
        if not isinstance(p, dict):
            continue
        target = p.get("target") or {}
        src = p.get("path") if p.get("path") else p.get("patch")
        for doc in read(src) if p.get("path") else (list(yaml.safe_load_all(src)) if isinstance(src, str) else []):
            jobs.append((doc, target))

    for doc, target in jobs:
        if isinstance(doc, list):  # JSON 6902 needs a target
            for i, res in enumerate(resources):
                if _matches(res, target.get("kind"), target.get("name")) and target:
                    _json_patch(res, doc)
        elif isinstance(doc, dict) and doc.get("kind"):
            kind = target.get("kind") or doc.get("kind")
            name = target.get("name") or (doc.get("metadata") or {}).get("name")
            for i, res in enumerate(resources):
                if _matches(res, kind, name):
                    resources[i] = _merge(res, doc)
        elif isinstance(doc, dict) and target:  # patch body without kind, targeted
            for i, res in enumerate(resources):
                if _matches(res, target.get("kind"), target.get("name")):
                    resources[i] = _merge(res, doc)


def _transform(data: dict[str, Any], resources: list[dict[str, Any]]) -> None:
    ns = data.get("namespace")
    prefix, suffix = data.get("namePrefix") or "", data.get("nameSuffix") or ""
    labels = dict(data.get("commonLabels") or {})
    for entry in data.get("labels") or []:
        if isinstance(entry, dict):
            labels.update(entry.get("pairs") or {})
    renamed: dict[str, str] = {}
    for res in resources:
        meta = res.setdefault("metadata", {})
        if ns and res.get("kind") not in CLUSTER_SCOPED:
            meta["namespace"] = ns
        if (prefix or suffix) and meta.get("name"):
            new = f"{prefix}{meta['name']}{suffix}"
            if res.get("kind") == "Service":
                renamed[meta["name"]] = new
            meta["name"] = new
        if labels:
            meta["labels"] = {**(meta.get("labels") or {}), **labels}
            tmpl = ((res.get("spec") or {}).get("template")) or (
                (((res.get("spec") or {}).get("jobTemplate") or {}).get("spec") or {}).get("template")
            )
            if isinstance(tmpl, dict):
                tm = tmpl.setdefault("metadata", {})
                tm["labels"] = {**(tm.get("labels") or {}), **labels}
    if renamed:
        for res in resources:
            if res.get("kind") != "Ingress":
                continue
            for rule in (res.get("spec") or {}).get("rules") or []:
                for path in ((rule.get("http") or {}).get("paths") or []):
                    svc = ((path.get("backend") or {}).get("service")) or {}
                    if svc.get("name") in renamed:
                        svc["name"] = renamed[svc["name"]]
    for img in data.get("images") or []:
        if not isinstance(img, dict) or "name" not in img:
            continue
        for res in resources:
            pod = _pod_spec(res) or {}
            for c in (pod.get("containers") or []) + (pod.get("initContainers") or []):
                cur = str(c.get("image", ""))
                base = cur.rsplit(":", 1)[0] if ":" in cur.rsplit("/", 1)[-1] else cur
                if base == img["name"]:
                    c["image"] = f"{img.get('newName', base)}:{img['newTag']}" if img.get("newTag") else img.get(
                        "newName", base
                    )


def load_kustomization(root: Path, rel_dir: str, files: set[str], _stack: tuple[str, ...] = ()
                       ) -> list[dict[str, Any]]:
    kfile = find_kustomization(root, rel_dir)
    if not kfile or rel_dir in _stack:
        return []
    files.add(kfile)
    data = _load_map(root / kfile)
    resources: list[dict[str, Any]] = []
    for r in list(data.get("resources") or []) + list(data.get("bases") or []):
        if not isinstance(r, str) or "://" in r or r.startswith("git@"):
            continue
        target = posixpath.normpath(posixpath.join(rel_dir, r))
        if target.startswith("..") or not _inside(root, target):
            continue
        target_dir = "" if target == "." else target
        if (root / target).is_dir():
            resources += load_kustomization(root, target_dir, files, _stack + (rel_dir,))
        elif (root / target).is_file():
            files.add(target)
            resources += [d for d in _load_docs(root / target) if is_resource(d)]
    _apply_patches(root, rel_dir, data, resources, files)
    _transform(data, resources)
    return resources


def kustomize_unit(root: Path, rel_dir: str) -> Unit | None:
    files: set[str] = set()
    res = load_kustomization(root, rel_dir, files)
    if not res:
        return None
    name = posixpath.basename(rel_dir) if rel_dir else ""
    env = env_from_parts(rel_dir.split("/")) or (name if name and name not in ("base", "bases") else "default")
    return Unit("kustomize", env, res, files, CONF_PARSED, rel_dir or ".")


# ------------------------------------------------------------------ helm

def default_helm_runner(chart_dir: Path, value_files: list[Path]) -> str | None:
    if not shutil.which("helm"):
        return None
    cmd = ["helm", "template", chart_dir.name, str(chart_dir)]
    for v in value_files:
        cmd += ["-f", str(v)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 and out.stdout.strip() else None


def _deep_update(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _deep_update(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def _env_list(v: Any) -> list[dict[str, Any]]:
    if isinstance(v, dict):
        return [{"name": k, "value": x} for k, x in v.items() if isinstance(x, (str, int, float))]
    if isinstance(v, list):
        return [e for e in v if isinstance(e, dict) and "name" in e]
    return []


def synthesize(chart_name: str, values: dict[str, Any]) -> list[dict[str, Any]]:
    name = str(values.get("fullnameOverride") or values.get("nameOverride") or chart_name)
    img = values.get("image")
    if isinstance(img, dict):
        image = str(img.get("repository", ""))
        if img.get("tag"):
            image += f":{img['tag']}"
    else:
        image = str(img) if img else ""
    container: dict[str, Any] = {"name": name, "env": _env_list(values.get("env")) + _env_list(values.get("extraEnv"))}
    if image:
        container["image"] = image
    labels = {"app.kubernetes.io/name": name}
    meta: dict[str, Any] = {"name": name, "labels": labels}
    if values.get("namespace"):
        meta["namespace"] = str(values["namespace"])
    spec: dict[str, Any] = {"template": {"metadata": {"labels": labels}, "spec": {"containers": [container]}}}
    rep = values.get("replicaCount", values.get("replicas"))
    if isinstance(rep, int):
        spec["replicas"] = rep
    out = [{"apiVersion": "apps/v1", "kind": "Deployment", "metadata": meta, "spec": spec}]
    ing = values.get("ingress")
    if isinstance(ing, dict) and ing.get("enabled", True) and ing.get("hosts"):
        hosts = [h.get("host") if isinstance(h, dict) else h for h in ing["hosts"]]
        out.append({
            "apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
            "metadata": {"name": name, "namespace": meta.get("namespace")},
            "spec": {"rules": [{"host": h, "http": {"paths": [{"backend": {"service": {"name": name}}}]}}
                               for h in hosts if isinstance(h, str)]},
        })
        out.append({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name},
                    "spec": {"selector": labels}})
    return out


def helm_units(root: Path, chart_dir: str, files_under: list[str], runner: HelmRunner | None = None
               ) -> list[Unit]:
    runner = runner or default_helm_runner
    chart = _load_map(root / chart_dir / "Chart.yaml") if (root / chart_dir / "Chart.yaml").is_file() else {}
    if not chart:
        chart = _load_map(root / chart_dir / "Chart.yml")
    if chart.get("type") == "library":
        return []
    cname = str(chart.get("name") or posixpath.basename(chart_dir) or "chart")
    base_vals = root / chart_dir / "values.yaml"
    env_files: dict[str, str] = {}
    for rel in files_under:
        fn = posixpath.basename(rel)
        if posixpath.dirname(rel) != chart_dir:
            continue
        for pre in ("values-", "values."):
            if fn.startswith(pre) and fn.endswith((".yaml", ".yml")) and fn != f"values.{fn.rsplit('.', 1)[1]}":
                env_files[fn[len(pre):].rsplit(".", 1)[0]] = rel
    units: list[Unit] = []
    for env, rel in sorted(env_files.items()) or [("default", "")]:
        value_paths = ([base_vals] if base_vals.is_file() else []) + ([root / rel] if rel else [])
        used = {str(p.relative_to(root)) for p in value_paths}
        used.add(posixpath.join(chart_dir, "Chart.yaml") if chart_dir else "Chart.yaml")
        used |= {f for f in files_under if "/templates/" in f"/{f}"}
        rendered = runner(root / chart_dir, value_paths)
        if rendered:
            try:
                docs = [d for d in yaml.safe_load_all(rendered) if isinstance(d, dict) and is_resource(d)]
            except yaml.YAMLError:
                docs = []
            if docs:
                units.append(Unit("helm-template", env, docs, used, CONF_PARSED, chart_dir or "."))
                continue
        values: dict[str, Any] = {}
        for p in value_paths:
            values = _deep_update(values, _load_map(p))
        units.append(Unit("helm-values", env, synthesize(cname, values), used, CONF_VALUES_ONLY, chart_dir or "."))
    return units
