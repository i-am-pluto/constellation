"""Scanner discovery: scans constellation/graph/scanners/*/scanner.py for SCANNER or scanners()."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Iterable

import constellation.graph.scanners as _scanners_pkg
from constellation.graph.scanners.models import RepoContext
from constellation.graph.scanners.ports import Scanner


def _from_module(mod) -> list[Scanner]:
    found: list[Scanner] = []
    single = getattr(mod, "SCANNER", None)
    if single is not None:
        found.append(single() if isinstance(single, type) else single)
    factory = getattr(mod, "scanners", None)
    if callable(factory):
        found.extend(s() if isinstance(s, type) else s for s in factory())
    return found


class ScannerRegistry:
    def __init__(self, scanners: Iterable[Scanner] = ()) -> None:
        self._by_name: dict[str, Scanner] = {}
        for s in scanners:
            self.register(s)

    def register(self, scanner: Scanner) -> None:
        name = scanner.name
        if name in self._by_name and self._by_name[name] is not scanner:
            raise ValueError(f"duplicate scanner name: {name}")
        self._by_name[name] = scanner

    def list(self) -> list[Scanner]:
        return [self._by_name[n] for n in sorted(self._by_name)]

    def get(self, name: str) -> Scanner:
        return self._by_name[name]

    def select(self, repo_ctx: RepoContext) -> list[Scanner]:
        return [s for s in self.list() if s.supports(repo_ctx)]


def discover(package=None) -> ScannerRegistry:
    """Import <package>.<sub>.scanner for each subpackage; a subpackage without scanner.py is skipped.
    Import errors inside a scanner module propagate."""
    package = package or _scanners_pkg
    registry = ScannerRegistry()
    for info in pkgutil.iter_modules(package.__path__):
        if not info.ispkg:
            continue
        modname = f"{package.__name__}.{info.name}.scanner"
        try:
            mod = importlib.import_module(modname)
        except ModuleNotFoundError as exc:
            if exc.name == modname:
                continue
            raise
        for s in _from_module(mod):
            registry.register(s)
    return registry
