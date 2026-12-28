"""Backstage catalog-info.yaml scanner (deterministic)."""

from __future__ import annotations

from collections.abc import Sequence

from constellation.graph.scanners.backstage.parse import SCANNER_NAME, parse_catalog
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.walker import classify, walk_repo


class BackstageScanner(Scanner):
    name = SCANNER_NAME

    def supports(self, repo_ctx: RepoContext) -> bool:
        return any(e.kind == "backstage" for e in walk_repo(repo_ctx.root))

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        if changed_files is None:
            paths = [e.path for e in walk_repo(repo_ctx.root) if e.kind == "backstage"]
        else:
            paths = sorted(p for p in changed_files if classify(p) == "backstage")
        nodes, edges = {}, {}
        for rel in paths:
            f = repo_ctx.root / rel
            if not f.is_file():
                continue
            res = parse_catalog(f.read_text(encoding="utf-8", errors="replace"), rel, repo_ctx.repo_id)
            for n in res.nodes:
                if n.id not in nodes or n.confidence > nodes[n.id].confidence:
                    nodes[n.id] = n
            for e in res.edges:
                if e.id not in edges or e.confidence > edges[e.id].confidence:
                    edges[e.id] = e
        return ScanResult(nodes=list(nodes.values()), edges=list(edges.values()))


SCANNER = BackstageScanner
