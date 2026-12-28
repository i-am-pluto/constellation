"""Optional adapter for the `code-review-graph` CLI (CRG), exposed as a Scanner.

Verified against a real run (code-review-graph 2.4.0.1, graph.db metadata schema_version "15"; see
docs/code-graph-real-run.md and tests/scanners/adapters/fixtures/real/). Other schema versions
degrade to an empty result with a warning (safe fallback to tree-sitter) until they are checked.

Rules honoured: never run install/init/uninstall (only `--version` and `build`); graph.db is built
in a scratch dir, opened read-only and its rows copied; nothing from the tool's DB is persisted.
The tool still drops a `.code-review-graph/` dir (a .gitignore) into the scanned repo even with
--data-dir, so the adapter removes it afterwards when it did not exist before. Only code-level
facts are produced (code_facts); no cross-service nodes/edges.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from constellation.graph.model.models import CodeFact, scanner_source
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner

log = logging.getLogger(__name__)

TOOL = "code-review-graph"
# "15" verified on code-review-graph 2.4.0.1; "fixture-v1" is the legacy hand-written test schema.
ALLOWED_SCHEMA_VERSIONS = frozenset({"15", "fixture-v1"})
SYMBOL_KINDS = {"Class", "Function", "Type", "Test"}
# CRG edge kind -> code_fact kind (names verified; CONTAINS/YamlPath/JsonPath are not mapped)
EDGE_KINDS = {"CALLS": "call", "IMPORTS_FROM": "import", "INHERITS": "inherits", "TESTED_BY": "tested_by"}
CONF_EXTRACTED, CONF_INFERRED, CONF_UNRESOLVED = 0.9, 0.6, 0.4

Runner = Callable[..., subprocess.CompletedProcess]


def _run(args: Sequence[str], cwd: Path | None = None, timeout: int = 600, env=None):
    return subprocess.run(list(args), cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


class CrgScanner(Scanner):
    name = "crg"

    def __init__(self, runner: Runner | None = None, which: Callable[[str], str | None] = shutil.which,
                 allowed_versions: frozenset[str] = ALLOWED_SCHEMA_VERSIONS, timeout: int = 600) -> None:
        self._run = runner or _run
        self._which = which
        self._allowed = allowed_versions
        self._timeout = timeout
        self.warnings: list[str] = []

    def supports(self, repo_ctx: RepoContext) -> bool:
        if not self._which(TOOL) or not Path(repo_ctx.root).is_dir():
            return False
        try:
            return self._run([TOOL, "--version"], timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        self.warnings = []
        root = Path(repo_ctx.root)
        pollution = root / ".code-review-graph"
        had_pollution = pollution.exists()
        with tempfile.TemporaryDirectory(prefix="crg-") as tmp:
            # Always a full build into a scratch dir (nothing persisted); filter afterwards.
            try:
                proc = self._run([TOOL, "build", "--data-dir", tmp, "--skip-flows", "-q"], cwd=root,
                                 timeout=self._timeout, env={**os.environ, "CRG_DATA_DIR": tmp})
            except (OSError, subprocess.SubprocessError) as exc:
                return self._degraded(f"crg build failed to run: {exc}")
            if not had_pollution and pollution.is_dir():
                shutil.rmtree(pollution, ignore_errors=True)
            if proc.returncode != 0:
                return self._degraded(f"crg build exit {proc.returncode}")
            db = Path(tmp) / "graph.db"
            if not db.is_file():
                return self._degraded("crg produced no graph.db")
            try:
                return self._parse(db, repo_ctx, set(changed_files) if changed_files is not None else None)
            except sqlite3.Error as exc:
                return self._degraded(f"crg graph.db unreadable: {exc}")

    def _degraded(self, msg: str) -> ScanResult:
        self.warnings.append(msg)
        log.warning("crg adapter degraded: %s", msg)
        return ScanResult()

    def _parse(self, db: Path, ctx: RepoContext, only: set[str] | None) -> ScanResult:
        rows = self._read_rows(db)
        if isinstance(rows, ScanResult):
            return rows
        nodes, edges = rows
        rel = _relativizer(ctx.root)
        source = scanner_source(self.name, TOOL)
        facts, known = _node_facts(nodes, ctx.repo_id, source, only, rel)
        facts += _edge_facts(edges, ctx.repo_id, source, only, rel, known)
        return ScanResult(code_facts=facts)

    def _read_rows(self, db: Path) -> tuple[list[sqlite3.Row], list[sqlite3.Row]] | ScanResult:
        """(node rows, edge rows), or the degraded result for a schema version not checked."""
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()
            version = row["value"] if row else None
            if version not in self._allowed:
                return self._degraded(f"unknown crg schema version {version!r}")
            return conn.execute("SELECT * FROM nodes").fetchall(), conn.execute("SELECT * FROM edges").fetchall()
        finally:
            conn.close()


def _relativizer(root: Path) -> Callable[[str | None], str | None]:
    prefix = str(Path(root).resolve()).rstrip("/") + "/"

    def rel(s: str | None) -> str | None:
        return s.replace(prefix, "") if s else s

    return rel


def _node_facts(nodes: list[sqlite3.Row], repo_id: str, source: str, only: set[str] | None,
                rel: Callable[[str | None], str | None]) -> tuple[list[CodeFact], set[str]]:
    """(file and symbol facts, every qualified name the tool knows)."""
    facts: list[CodeFact] = []
    known: set[str] = set()
    for n in nodes:
        path, qn = rel(n["file_path"]), rel(n["qualified_name"])
        known.add(qn)
        if only is not None and path not in only:
            continue
        if n["kind"] == "File":
            facts.append(CodeFact(repo_id=repo_id, kind="file", key=path, path=path, source=source,
                                  confidence=CONF_EXTRACTED,
                                  props={"language": n["language"], "file_hash": n["file_hash"]}))
        elif n["kind"] in SYMBOL_KINDS:
            facts.append(CodeFact(
                repo_id=repo_id, kind="symbol", key=qn, path=path, source=source,
                confidence=CONF_EXTRACTED,
                props={"symbol_kind": n["kind"].lower(), "name": n["name"], "language": n["language"],
                       "line_start": n["line_start"], "line_end": n["line_end"],
                       "is_test": bool(n["is_test"])}))
    return facts, known


def _edge_facts(edges: list[sqlite3.Row], repo_id: str, source: str, only: set[str] | None,
                rel: Callable[[str | None], str | None], known: set[str]) -> list[CodeFact]:
    facts: list[CodeFact] = []
    for e in edges:
        kind = EDGE_KINDS.get(e["kind"])
        path = rel(e["file_path"])
        if kind is None or (only is not None and path not in only):
            continue
        src, dst = rel(e["source_qualified"]), rel(e["target_qualified"])
        conf, resolution = _edge_confidence(e, dst in known)
        facts.append(CodeFact(repo_id=repo_id, kind=kind, key=f"{src}>{dst}", path=path, source=source,
                              confidence=conf,
                              props={"src": src, "dst": dst, "line": e["line"], "resolution": resolution}))
    return facts


def _edge_confidence(edge: sqlite3.Row, target_known: bool) -> tuple[float, str]:
    """(confidence, resolution) from the tool's tier, capped by its own confidence."""
    if not target_known or edge["confidence_tier"] == "UNRESOLVED":
        conf, resolution = CONF_UNRESOLVED, "unresolved"
    elif edge["confidence_tier"] == "EXTRACTED":
        conf, resolution = CONF_EXTRACTED, "extracted"
    else:
        conf, resolution = CONF_INFERRED, str(edge["confidence_tier"]).lower()
    if edge["confidence"] is not None:
        conf = min(conf, float(edge["confidence"]))
    return conf, resolution
