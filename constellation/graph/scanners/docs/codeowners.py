"""CODEOWNERS -> owned_by edges from the repository, its applications and its documents."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path, PurePosixPath

from constellation.graph.model.models import EdgeType
from constellation.graph.scanners.docs.document_edges import DocumentEdges
from constellation.graph.scanners.docs.parties import PartyDirectory
from constellation.graph.scanners.models import RepoContext

CONF_CODEOWNERS = 0.90
CODEOWNERS_PATHS = ("CODEOWNERS", ".github/CODEOWNERS", ".gitlab/CODEOWNERS", "docs/CODEOWNERS")
APP_CONTAINERS = {"services", "apps", "packages", "cmd", "libs", "modules", "projects"}


def add_codeowners_edges(root: Path, repo_ctx: RepoContext, md_paths: list[str], doc_ids: dict[str, str],
                         parties: PartyDirectory, edges: DocumentEdges) -> None:
    """Only the first CODEOWNERS file found counts."""
    for rel in CODEOWNERS_PATHS:
        f = root / rel
        if not f.is_file():
            continue
        for pattern, owners in _rules(f.read_text(encoding="utf-8", errors="replace")):
            pids: list[str] = []
            for tok in owners:
                pids += parties.from_token(tok, CONF_CODEOWNERS)
            if not pids:
                continue
            for src in _owned_subjects(pattern, repo_ctx, md_paths, doc_ids):
                for pid in pids:
                    edges.add(EdgeType.OWNED_BY, src, pid, CONF_CODEOWNERS,
                              {"via": "codeowners", "file": rel, "pattern": pattern})
        break


def _rules(text: str):
    """(pattern, owner tokens) per rule line; comments and section headers are skipped."""
    for raw in text.splitlines():
        line = raw.split(" #")[0].strip()
        if not line or line.startswith("#") or re.match(r"^\^?\[.*\]", line):
            continue
        pattern, *owners = line.split()
        yield pattern, owners


def _owned_subjects(pattern: str, repo_ctx: RepoContext, md_paths: list[str], doc_ids: dict[str, str]) -> list[str]:
    if pattern == "*":
        return [repo_ctx.repo_id]
    pat = pattern.lstrip("/")
    out: list[str] = []
    parts = PurePosixPath(pat.rstrip("/")).parts
    if len(parts) == 2 and parts[0].lower() in APP_CONTAINERS and "*" not in parts[1]:
        out.append(f"application:{parts[1].lower()}")
    if pat.endswith(".md") or "docs" in pat or "*" in pat:
        out += [doc_ids[p] for p in md_paths if p in doc_ids and _matches(p, pat)]
    return list(dict.fromkeys(out))


def _matches(path: str, pat: str) -> bool:
    base = pat.rstrip("/")
    return (fnmatch.fnmatch(path, base) or fnmatch.fnmatch(path, base + "/*")
            or (pat.endswith("/") and path.startswith(pat))
            or ("/" not in pat and fnmatch.fnmatch(PurePosixPath(path).name, pat)))
