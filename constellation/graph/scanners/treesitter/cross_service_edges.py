"""Lift per-file facts to edges between applications of one repository: an HTTP call that matches
another application's route, or an import of its package."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.treesitter.applications import owning_dir, package_names
from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.url_paths import normalize_path, split_url

CONF_EDGE_EXACT = 0.90
CONF_EDGE_FUZZY = 0.85
CONF_EDGE_IMPORT = 0.80
CONF_APPLICATION = 0.95

Route = tuple[str, str, str]  # (app_dir, method, normalized route)


class _Dependencies:
    """(client_dir, server_dir) -> (confidence, why); the most confident reason is kept."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], tuple[float, str]] = {}

    def note(self, src: str, dst: str, conf: float, why: str) -> None:
        if src != dst and self.found.get((src, dst), (0.0, ""))[0] < conf:
            self.found[(src, dst)] = (conf, why)


def lift_edges(ctx: RepoContext, facts: dict[str, FileFacts], app_dirs: list[str], source: str,
               result: ScanResult) -> None:
    """Append the dependency edges and their Application nodes to `result`."""
    if len(app_dirs) < 2:
        return  # a single application cannot depend on itself
    dependencies = _find_dependencies(ctx, facts, app_dirs)
    _emit(ctx, dependencies.found, source, result)


def _find_dependencies(ctx: RepoContext, facts: dict[str, FileFacts], app_dirs: list[str]) -> _Dependencies:
    root = Path(ctx.root)
    names = {d: package_names(root, d, ctx.name) for d in app_dirs}
    host_to_dir = {PurePosixPath(d).name.lower() if d else ctx.name.lower(): d for d in app_dirs}
    routes = _collect_routes(facts, app_dirs)
    dependencies = _Dependencies()
    for path, ff in sorted(facts.items()):
        cdir = owning_dir(path, app_dirs)
        if cdir is None:
            continue
        for h in ff.http_calls:
            _match_http_call(cdir, path, h, routes, host_to_dir, dependencies)
        for imp in ff.imports:
            _match_import(cdir, path, imp, names, dependencies)
    return dependencies


def _collect_routes(facts: dict[str, FileFacts], app_dirs: list[str]) -> list[Route]:
    routes: list[Route] = []
    for path, ff in facts.items():
        d = owning_dir(path, app_dirs)
        if d is None:
            continue
        routes.extend((d, r["method"], normalize_path(r["route"])) for r in ff.routes)
    return routes


def _match_http_call(cdir: str, path: str, call: dict, routes: list[Route], host_to_dir: dict[str, str],
                     dependencies: _Dependencies) -> None:
    parsed = split_url(call["url"])
    if parsed is None:
        return
    host, upath = parsed
    host_dir = None
    if host is not None and host not in ("localhost", "127.0.0.1"):
        host_dir = host_to_dir.get(host.split(":")[0])
        if host_dir is None:
            return  # external host, not a service of this repository
    for sdir, method, rpath in routes:
        if sdir == cdir or (host_dir is not None and sdir != host_dir):
            continue
        if method not in ("ANY", call["method"]):
            continue
        if upath == rpath:
            dependencies.note(cdir, sdir, CONF_EDGE_EXACT, f"{call['method']} {upath} ({path}:{call['line']})")
        elif rpath != "/" and upath.endswith(rpath):
            dependencies.note(cdir, sdir, CONF_EDGE_FUZZY,
                              f"{call['method']} {upath} ~ {rpath} ({path}:{call['line']})")


def _match_import(cdir: str, path: str, imported: dict, names: dict[str, set[str]],
                  dependencies: _Dependencies) -> None:
    mod = imported["module"]
    if mod.startswith("."):
        return
    top = re.split(r"[./]", mod.lstrip("@"), 1)[0].lower().replace("-", "_")
    full = mod.lower().replace("-", "_")
    for d, ns in names.items():
        if d != cdir and (top in ns or full in ns):
            dependencies.note(cdir, d, CONF_EDGE_IMPORT, f"import {mod} ({path}:{imported['line']})")


def _emit(ctx: RepoContext, lifted: dict[tuple[str, str], tuple[float, str]], source: str,
          result: ScanResult) -> None:
    def app_id(d: str) -> str:
        return f"application:{(PurePosixPath(d).name if d else ctx.name).lower()}"

    node_dirs: dict[str, str] = {}
    for (c, s), (conf, why) in sorted(lifted.items()):
        for d in (c, s):
            node_dirs[app_id(d)] = d
        result.edges.append(Edge(type=EdgeType.DEPENDS_ON, src=app_id(c), dst=app_id(s), confidence=conf,
                                 source=source, props={"via": why}))
        if "import " not in why:
            result.edges.append(Edge(type=EdgeType.CALLED_BY, src=app_id(s), dst=app_id(c), confidence=conf,
                                     source=source, props={"via": why}))
    for nid, d in sorted(node_dirs.items()):
        result.nodes.append(Node(id=nid, type=NodeType.APPLICATION, name=nid.split(":", 1)[1],
                                 confidence=CONF_APPLICATION, source=source,
                                 props={"root": d or ".", "repo_id": ctx.repo_id}))
