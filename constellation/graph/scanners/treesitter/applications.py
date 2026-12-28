"""The applications inside one repository: the nearest ancestor directory holding a manifest."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from constellation.graph.scanners.models import FileEntry

MANIFESTS = {"package.json", "pyproject.toml", "setup.py", "pom.xml", "go.mod", "build.gradle"}


def application_dirs(entries: Sequence[FileEntry]) -> list[str]:
    """Directories holding a manifest; "" is the repository root."""
    return sorted({"" if (par := str(PurePosixPath(e.path).parent)) == "." else par
                   for e in entries if PurePosixPath(e.path).name in MANIFESTS})


def owning_dir(path: str, app_dirs: list[str]) -> str | None:
    best = None
    for d in app_dirs:
        if d == "" or path.startswith(d + "/"):
            if best is None or len(d) > len(best):
                best = d
    return best


def package_names(root: Path, app_dir: str, default: str) -> set[str]:
    """Names other code may import this application by: its directory and declared package names."""
    names = {PurePosixPath(app_dir).name or default}
    base = root / app_dir if app_dir else root
    pj = base / "package.json"
    try:
        if pj.is_file():
            n = json.loads(pj.read_text(encoding="utf-8")).get("name")
            if n:
                names.add(n)
        pp = base / "pyproject.toml"
        if pp.is_file():
            m = re.search(r'^name\s*=\s*"([^"]+)"', pp.read_text(encoding="utf-8"), re.M)
            if m:
                names.add(m.group(1))
    except (OSError, ValueError):
        pass
    return {n.lower().replace("-", "_") for n in names}
