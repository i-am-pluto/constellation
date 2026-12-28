"""Which manifest units a repository has: Helm charts, then Kustomize overlays, then the plain files
none of them used. With `changed`, only units built from a changed file are returned."""

from __future__ import annotations

import posixpath
from pathlib import Path

from constellation.graph.scanners.manifests.helm import HelmRunner, helm_units
from constellation.graph.scanners.manifests.kustomize import kustomize_refs, kustomize_unit, load_kustomization
from constellation.graph.scanners.manifests.models import Unit
from constellation.graph.scanners.manifests.yaml_documents import plain_unit
from constellation.graph.scanners.models import FileEntry
from constellation.graph.scanners.walker import walk_repo

CHART_FILES = ("chart.yaml", "chart.yml")


def discover_units(root: Path, changed: set[str] | None, helm_runner: HelmRunner | None = None) -> list[Unit]:
    entries = walk_repo(root)
    paths = [e.path for e in entries]
    units: list[Unit] = []
    consumed: set[str] = set()  # files that are not scanned again as plain YAML

    chart_dirs = sorted(posixpath.dirname(p) for p in paths if posixpath.basename(p).lower() in CHART_FILES)
    for cd in chart_dirs:
        under = [p for p in paths if (p.startswith(cd + "/") if cd else True)]
        consumed.update(under)
        if changed is None or changed & set(under):
            units += helm_units(root, cd, under, helm_runner)

    units += _kustomize_units(root, entries, chart_dirs, consumed, changed)
    units += _plain_units(root, entries, consumed, changed)
    return units


def _kustomize_units(root: Path, entries: list[FileEntry], chart_dirs: list[str], consumed: set[str],
                     changed: set[str] | None) -> list[Unit]:
    """Units of the overlays no other kustomization references; adds every file used to `consumed`."""
    kdirs = sorted(
        posixpath.dirname(e.path) for e in entries
        if e.kind == "kustomize" and not any(e.path.startswith(c + "/") for c in chart_dirs if c)
    )
    referenced = {t for d in kdirs for t in kustomize_refs(root, d)}
    units: list[Unit] = []
    for kd in kdirs:
        if kd in referenced:
            files: set[str] = set()
            load_kustomization(root, kd, files)  # mark base files consumed
            consumed |= files
            continue
        u = kustomize_unit(root, kd)
        if u:
            consumed |= u.files
            if changed is None or changed & u.files:
                units.append(u)
    return units


def _plain_units(root: Path, entries: list[FileEntry], consumed: set[str], changed: set[str] | None
                 ) -> list[Unit]:
    units: list[Unit] = []
    for e in entries:
        if e.kind in ("yaml", "helm") and e.path not in consumed and (changed is None or e.path in changed):
            u = plain_unit(root, e.path)
            if u:
                units.append(u)
    return units
