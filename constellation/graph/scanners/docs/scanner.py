"""Docs and ownership scanner: markdown docs -> Document nodes, CODEOWNERS/prose -> Party + owned_by.

Deterministic. Document and CODEOWNERS facts use confidence 0.95/0.90; prose ownership mentions 0.5.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from constellation.graph.model.models import EdgeType, Node, NodeType, scanner_source
from constellation.graph.scanners.docs.codeowners import APP_CONTAINERS, CODEOWNERS_PATHS, add_codeowners_edges
from constellation.graph.scanners.docs.document_edges import DocumentEdges
from constellation.graph.scanners.docs.markdown_documents import classify_doc, parse_markdown
from constellation.graph.scanners.docs.parties import PartyDirectory
from constellation.graph.scanners.docs.prose_ownership import prose_owners
from constellation.graph.scanners.docs.staleness import covers_path, document_updated, freshness_props
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.walker import walk_repo

NAME = "docs"
SOURCE = scanner_source(NAME)
CONF_DOC = 0.95
CONF_PROSE = 0.5


def subject_of(path: str, repo_ctx: RepoContext) -> tuple[str, str]:
    """(subject node id, covered directory). Docs under services/<x>/ etc. document application:<x>."""
    parts = PurePosixPath(path).parts
    if len(parts) >= 3 and parts[0].lower() in APP_CONTAINERS:
        return f"application:{parts[1].lower()}", "/".join(parts[:2])
    d = str(PurePosixPath(path).parent)
    return repo_ctx.repo_id, "" if d == "." else d


def _rescan_targets(repo_ctx: RepoContext, changed_files: Sequence[str], all_paths: list[str],
                    md_paths: list[str]) -> tuple[list[str], bool]:
    """(documents to re-read, whether CODEOWNERS changed): changed documents and those covering
    changed code."""
    changed = set(changed_files)
    changed_code = [p for p in changed if p not in set(md_paths) and p in set(all_paths)]
    targets = [
        p for p in md_paths
        if p in changed or any(covers_path(subject_of(p, repo_ctx)[1], c) for c in changed_code)
    ]
    do_codeowners = any(p in changed for p in CODEOWNERS_PATHS)
    if do_codeowners:  # owner edges target documents, so re-evaluate all of them
        targets = md_paths
    return targets, do_codeowners


class DocsScanner(Scanner):
    name = NAME

    def supports(self, repo_ctx: RepoContext) -> bool:
        root = Path(repo_ctx.root)
        if any((root / p).is_file() for p in CODEOWNERS_PATHS):
            return True
        return any(e.kind == "markdown" for e in walk_repo(root))

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        root = Path(repo_ctx.root)
        entries = walk_repo(root)
        all_paths = [e.path for e in entries]
        md_paths = [e.path for e in entries if e.kind == "markdown"]
        code_paths = [p for p in all_paths if p not in set(md_paths)]
        if changed_files is None:
            doc_targets, do_codeowners = md_paths, True
        else:
            doc_targets, do_codeowners = _rescan_targets(repo_ctx, changed_files, all_paths, md_paths)

        parties = PartyDirectory(SOURCE)
        edges = DocumentEdges(SOURCE)
        nodes, doc_ids = self._scan_documents(root, repo_ctx, doc_targets, code_paths, parties, edges)
        if do_codeowners:
            add_codeowners_edges(root, repo_ctx, md_paths, doc_ids, parties, edges)

        nodes.update(parties.nodes)
        return ScanResult(nodes=list(nodes.values()), edges=list(edges.by_id.values()))

    def _scan_documents(self, root: Path, repo_ctx: RepoContext, doc_targets: list[str], code_paths: list[str],
                        parties: PartyDirectory, edges: DocumentEdges
                        ) -> tuple[dict[str, Node], dict[str, str]]:
        """Document nodes by id and document ids by path, of the targets that are a known kind."""
        now = datetime.now(timezone.utc)
        nodes: dict[str, Node] = {}
        doc_ids = {path: f"document:{repo_ctx.repo_id.split(':', 1)[1]}/{path}" for path in doc_targets}
        for path in doc_targets:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            title, fm_date, body = parse_markdown(text, PurePosixPath(path).stem)
            kind = classify_doc(path, title)
            if kind is None:
                del doc_ids[path]
                continue
            subject, covers = subject_of(path, repo_ctx)
            updated = document_updated(root, path, fm_date)
            props = {"path": path, "title": title, "kind": kind,
                     **freshness_props(root, covers, updated, code_paths)}
            doc_id = doc_ids[path]
            nodes[doc_id] = Node(id=doc_id, type=NodeType.DOCUMENT, name=title, props=props,
                                 confidence=CONF_DOC, source=SOURCE, last_verified_at=now)
            edges.add(EdgeType.DOCUMENTED_IN, subject, doc_id, CONF_DOC)
            for pid in prose_owners(body, parties, CONF_PROSE):
                edges.add(EdgeType.OWNED_BY, subject, pid, CONF_PROSE, {"via": "prose", "doc": path})
        return nodes, doc_ids


SCANNER = DocsScanner
