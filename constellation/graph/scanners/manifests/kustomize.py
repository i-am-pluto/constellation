"""Kustomize overlays: follow a kustomization's resources, then apply its patches and transforms."""

from __future__ import annotations

import posixpath
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from constellation.graph.scanners.manifests.kustomize_patches import apply_patches
from constellation.graph.scanners.manifests.kustomize_transforms import apply_transforms
from constellation.graph.scanners.manifests.models import CONF_PARSED, Unit
from constellation.graph.scanners.manifests.yaml_documents import env_from_parts, inside, is_resource, load_docs, load_map

KUSTOMIZE_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")


def find_kustomization(root: Path, rel_dir: str) -> str | None:
    for n in KUSTOMIZE_NAMES:
        cand = posixpath.join(rel_dir, n) if rel_dir else n
        if (root / cand).is_file():
            return cand
    return None


def _local_targets(root: Path, rel_dir: str, data: dict[str, Any]) -> Iterator[str]:
    """Normalised repo-relative targets of resources/bases (local only); "" is the repository root."""
    for r in list(data.get("resources") or []) + list(data.get("bases") or []):
        if not isinstance(r, str) or "://" in r or r.startswith("git@"):
            continue
        target = posixpath.normpath(posixpath.join(rel_dir, r))
        if not target.startswith("..") and inside(root, target):
            yield "" if target == "." else target


def kustomize_refs(root: Path, rel_dir: str) -> list[str]:
    kfile = find_kustomization(root, rel_dir)
    if not kfile:
        return []
    return list(_local_targets(root, rel_dir, load_map(root / kfile)))


def load_kustomization(root: Path, rel_dir: str, files: set[str], _stack: tuple[str, ...] = ()
                       ) -> list[dict[str, Any]]:
    """The resources of the kustomization in `rel_dir`; every file read is added to `files`."""
    kfile = find_kustomization(root, rel_dir)
    if not kfile or rel_dir in _stack:
        return []
    files.add(kfile)
    data = load_map(root / kfile)
    resources: list[dict[str, Any]] = []
    for target in _local_targets(root, rel_dir, data):
        if (root / target).is_dir():
            resources += load_kustomization(root, target, files, _stack + (rel_dir,))
        elif (root / target).is_file():
            files.add(target)
            resources += [d for d in load_docs(root / target) if is_resource(d)]
    apply_patches(root, rel_dir, data, resources, files)
    apply_transforms(data, resources)
    return resources


def kustomize_unit(root: Path, rel_dir: str) -> Unit | None:
    files: set[str] = set()
    res = load_kustomization(root, rel_dir, files)
    if not res:
        return None
    name = posixpath.basename(rel_dir) if rel_dir else ""
    env = env_from_parts(rel_dir.split("/")) or (name if name and name not in ("base", "bases") else "default")
    return Unit("kustomize", env, res, files, CONF_PARSED, rel_dir or ".")
