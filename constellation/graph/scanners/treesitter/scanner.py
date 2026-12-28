"""Tree-sitter scanner: code_facts for every supported file; cross-service relationships lifted to edges.

- code_facts kinds: symbol, import, call, route, http_call (keyed to the Repository).
- Lifted edges (confidence 0.8-0.9, source scanner:treesitter):
    * an http_call whose URL matches a route owned by a different application (same repository)
      -> depends_on(client_app -> server_app) and called_by(server_app -> client_app)
    * an import of another application's package (same repository) -> depends_on
- "Application" here is the nearest ancestor directory holding a manifest (package.json, pyproject.toml,
  setup.py, pom.xml, go.mod, build.gradle); a repo with one manifest at its root is a single application.
- Unsupported languages / missing grammars are skipped and recorded in `Scanner.notes`, never an error.
- Incremental: facts of changed files are returned; per-file facts are cached in memory by content hash so
  edge lifting still sees routes of unchanged files without re-parsing them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from constellation.graph.model.models import scanner_source
from constellation.graph.scanners.models import FileEntry, RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.treesitter.applications import application_dirs
from constellation.graph.scanners.treesitter.code_facts import code_facts
from constellation.graph.scanners.treesitter.cross_service_edges import lift_edges
from constellation.graph.scanners.treesitter.extract import extract_file
from constellation.graph.scanners.treesitter.grammars import EXT_LANG, language_available
from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.walker import DEFAULT_MAX_FILE_BYTES, walk_repo

NAME = "treesitter"
SOURCE = scanner_source(NAME)


def _lang_of(path: str) -> str | None:
    return EXT_LANG.get(PurePosixPath(path).suffix.lower())


class TreeSitterScanner(Scanner):
    name = NAME

    def __init__(self, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> None:
        self._max = max_file_bytes
        self._cache: dict[tuple[str, str], tuple[str, FileFacts]] = {}  # (repo_id, path) -> (hash, facts)
        self.notes: list[str] = []

    def supports(self, repo_ctx: RepoContext) -> bool:
        return any(_lang_of(e.path) for e in walk_repo(repo_ctx.root, self._max))

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        self.notes = []
        root = Path(repo_ctx.root)
        entries = walk_repo(root, self._max)
        app_dirs = application_dirs(entries)
        changed = None if changed_files is None else {c for c in changed_files}
        self._forget_deleted_files(repo_ctx.repo_id, {e.path for e in entries})
        facts_by_file = self._facts_by_file(repo_ctx.repo_id, root, entries)

        # code_facts: changed files only on incremental runs
        result = ScanResult()
        for path, ff in sorted(facts_by_file.items()):
            if changed is not None and path not in changed:
                continue
            result.code_facts.extend(code_facts(repo_ctx.repo_id, path, _lang_of(path), SOURCE, ff))

        # cross-service edges: always over the whole repo
        lift_edges(repo_ctx, facts_by_file, app_dirs, SOURCE, result)
        return result

    def _forget_deleted_files(self, repo_id: str, all_paths: set[str]) -> None:
        for key in [k for k in self._cache if k[0] == repo_id and k[1] not in all_paths]:
            del self._cache[key]

    def _facts_by_file(self, repo_id: str, root: Path, entries: list[FileEntry]) -> dict[str, FileFacts]:
        """Facts of every supported file; notes the languages whose grammar is missing."""
        facts_by_file: dict[str, FileFacts] = {}
        unsupported: dict[str, int] = {}
        for e in entries:
            lang = _lang_of(e.path)
            if lang is None:
                continue
            if not language_available(lang):
                unsupported[lang] = unsupported.get(lang, 0) + 1
                continue
            facts = self._cached_facts(repo_id, root, e.path, lang)
            if facts is not None:
                facts_by_file[e.path] = facts
        for lang, n in sorted(unsupported.items()):
            self.notes.append(f"skipped {n} {lang} file(s): grammar not available")
        return facts_by_file

    def _cached_facts(self, repo_id: str, root: Path, path: str, lang: str) -> FileFacts | None:
        """The file is re-parsed only when its content hash changed."""
        data = (root / path).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        cached = self._cache.get((repo_id, path))
        if cached and cached[0] == digest:
            return cached[1]
        facts = extract_file(lang, data)
        if facts is not None:
            self._cache[(repo_id, path)] = (digest, facts)
        return facts


SCANNER = TreeSitterScanner
