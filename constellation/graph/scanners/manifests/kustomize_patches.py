"""The patches of a kustomization: strategic-merge and JSON 6902, from files or inline."""

from __future__ import annotations

import copy
import posixpath
from pathlib import Path
from typing import Any

import yaml

from constellation.graph.scanners.manifests.yaml_documents import inside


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
        return _merge_named_items(base, patch)
    return copy.deepcopy(patch)


def _merge_named_items(base: list[Any], patch: list[Any]) -> list[Any]:
    out = [copy.deepcopy(x) for x in base]
    index = {x["name"]: i for i, x in enumerate(out)}
    for p in patch:
        if p["name"] in index:
            out[index[p["name"]]] = _merge(out[index[p["name"]]], p)
        else:
            out.append(copy.deepcopy(p))
    return out


def _json_patch(doc: dict[str, Any], ops: list[Any]) -> None:
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in ("add", "replace", "remove"):
            continue
        keys = [k.replace("~1", "/").replace("~0", "~") for k in str(op.get("path", "")).split("/")[1:]]
        if not keys:
            continue
        try:
            _apply_operation(doc, keys, op)
        except (KeyError, IndexError, ValueError, TypeError):
            continue


def _apply_operation(doc: dict[str, Any], keys: list[str], op: dict[str, Any]) -> None:
    cur: Any = doc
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


def _matches(res: dict[str, Any], kind: str | None, name: str | None) -> bool:
    return (kind is None or res.get("kind") == kind) and (
        name is None or (res.get("metadata") or {}).get("name") == name
    )


def _read_patch(root: Path, rel_dir: str, entry: Any, files: set[str]) -> list[Any]:
    """The documents of a patch given inline or as a path; a file that is read is added to `files`."""
    if not isinstance(entry, str):
        return []
    if "\n" in entry or ":" in entry.split("\n", 1)[0]:  # inline
        try:
            return list(yaml.safe_load_all(entry))
        except yaml.YAMLError:
            return []
    rel = posixpath.normpath(posixpath.join(rel_dir, entry))
    if not inside(root, rel) or not (root / rel).is_file():
        return []
    files.add(rel)
    try:
        return list(yaml.safe_load_all((root / rel).read_text(encoding="utf-8", errors="replace")))
    except yaml.YAMLError:
        return []


def _collect_patches(root: Path, rel_dir: str, data: dict[str, Any], files: set[str]
                     ) -> list[tuple[Any, dict[str, Any]]]:
    """(patch document, target selector) for every patch of the kustomization."""
    jobs: list[tuple[Any, dict[str, Any]]] = []
    for e in data.get("patchesStrategicMerge") or []:
        for doc in _read_patch(root, rel_dir, e, files):
            jobs.append((doc, {}))
    for p in data.get("patches") or []:
        if not isinstance(p, dict):
            continue
        target = p.get("target") or {}
        src = p.get("path") if p.get("path") else p.get("patch")
        if p.get("path"):
            docs = _read_patch(root, rel_dir, src, files)
        else:
            docs = list(yaml.safe_load_all(src)) if isinstance(src, str) else []
        jobs += [(doc, target) for doc in docs]
    return jobs


def _merge_into_matching(resources: list[dict[str, Any]], patch: dict[str, Any], kind: str | None,
                         name: str | None) -> None:
    for i, res in enumerate(resources):
        if _matches(res, kind, name):
            resources[i] = _merge(res, patch)


def _apply_patch(resources: list[dict[str, Any]], doc: Any, target: dict[str, Any]) -> None:
    if isinstance(doc, list):  # JSON 6902 needs a target
        for res in resources:
            if _matches(res, target.get("kind"), target.get("name")) and target:
                _json_patch(res, doc)
    elif isinstance(doc, dict) and doc.get("kind"):
        kind = target.get("kind") or doc.get("kind")
        name = target.get("name") or (doc.get("metadata") or {}).get("name")
        _merge_into_matching(resources, doc, kind, name)
    elif isinstance(doc, dict) and target:  # patch body without kind, targeted
        _merge_into_matching(resources, doc, target.get("kind"), target.get("name"))


def apply_patches(root: Path, rel_dir: str, data: dict[str, Any], resources: list[dict[str, Any]],
                  files: set[str]) -> None:
    for doc, target in _collect_patches(root, rel_dir, data, files):
        _apply_patch(resources, doc, target)
