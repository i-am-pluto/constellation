"""Shared helpers for config scanners: result builder, file selection, ConfigScanner base."""

from __future__ import annotations

import re
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar

import yaml

from constellation.graph.models import (
    EDGE_TYPE_REGISTRY,
    CodeFact,
    Edge,
    EdgeType,
    Node,
    NodeType,
    scanner_source,
)
from constellation.scanners.base import RepoContext, ScanResult, Scanner
from constellation.scanners.walker import walk_repo

EXPLICIT = 0.9  # fact stated verbatim in a config file
HINT = 0.6  # inferred from naming / dependency / image conventions
WEAK_EXPLICIT = 0.7  # explicit file, but identity (e.g. which application) is inferred

PARSE_ERRORS = (yaml.YAMLError, tomllib.TOMLDecodeError, ET.ParseError, ValueError, UnicodeError)


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9_.-]+", "-", text.lower().lstrip("@")).strip("-")
    return s or "root"


def dir_of(rel: str) -> str:
    d = str(PurePosixPath(rel).parent)
    return "" if d == "." else d


class Builder:
    """Collects nodes/edges/code_facts, de-duplicating by id (higher confidence wins, props merge)."""

    def __init__(self, scanner_name: str) -> None:
        self.source = scanner_source(scanner_name)
        self._nodes: dict[str, Node] = {}
        self._edges: dict[str, Edge] = {}
        self._facts: dict[tuple[str, str, str], CodeFact] = {}

    def node(self, type_: NodeType, key: str, name: str, props: dict[str, Any] | None = None,
             conf: float = EXPLICIT) -> str:
        nid = f"{type_.value}:{key}"
        new = Node(id=nid, type=type_, name=name, props=dict(props or {}), confidence=conf, source=self.source)
        old = self._nodes.get(nid)
        if old is None:
            self._nodes[nid] = new
        else:
            merged = {**new.props, **old.props} if old.confidence >= conf else {**old.props, **new.props}
            best = old if old.confidence >= conf else new
            best.props = merged
            self._nodes[nid] = best
        return nid

    def connector(self, category: str, subtype: str, conf: float = HINT) -> str:
        return self.node(NodeType.CONNECTOR, subtype, subtype,
                         {"category": category, "subtype": subtype}, conf)

    def edge(self, type_: EdgeType, src: str, dst: str, conf: float = EXPLICIT,
             props: dict[str, Any] | None = None) -> None:
        pair = (NodeType(src.split(":", 1)[0]), NodeType(dst.split(":", 1)[0]))
        if not EDGE_TYPE_REGISTRY[type_].allows(*pair):
            raise ValueError(f"edge {type_.value} not allowed for {pair[0].value}->{pair[1].value}")
        e = Edge(type=type_, src=src, dst=dst, props=dict(props or {}), confidence=conf, source=self.source)
        old = self._edges.get(e.id)
        if old is None or old.confidence < conf:
            self._edges[e.id] = e

    def fact(self, repo_id: str, kind: str, key: str, path: str, props: dict[str, Any] | None = None,
             conf: float = EXPLICIT) -> None:
        self._facts[(repo_id, kind, key)] = CodeFact(
            repo_id=repo_id, kind=kind, key=key, path=path, props=dict(props or {}),
            confidence=conf, source=self.source,
        )

    def result(self) -> ScanResult:
        return ScanResult(
            nodes=sorted(self._nodes.values(), key=lambda n: n.id),
            edges=sorted(self._edges.values(), key=lambda e: e.id),
            code_facts=sorted(self._facts.values(), key=lambda f: (f.kind, f.key)),
        )


def application_for(b: Builder, ctx: RepoContext, name: str, props: dict[str, Any] | None = None,
                    conf: float = WEAK_EXPLICIT) -> str:
    """Application node + repository contains edge."""
    app = b.node(NodeType.APPLICATION, slug(name), name, props, conf)
    b.edge(EdgeType.CONTAINS, ctx.repo_id, app, conf)
    return app


def load_yaml(text: str) -> Any:
    return yaml.safe_load(text)


class ConfigScanner(Scanner):
    """Base: subclasses define `name`, `matches(rel)` and `parse(ctx, rel, text, b)`."""

    name: ClassVar[str]

    @staticmethod
    def matches(rel: str) -> bool:  # overridden
        return False

    def candidates(self, ctx: RepoContext, changed_files: Sequence[str] | None) -> list[str]:
        paths = [e.path for e in walk_repo(ctx.root)] if changed_files is None else list(changed_files)
        root = Path(ctx.root)
        return sorted(p for p in set(paths) if self.matches(p) and (root / p).is_file())

    def supports(self, repo_ctx: RepoContext) -> bool:
        return bool(self.candidates(repo_ctx, None))

    def parse(self, ctx: RepoContext, rel: str, text: str, b: Builder) -> None:
        raise NotImplementedError

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        b = Builder(self.name)
        for rel in self.candidates(repo_ctx, changed_files):
            text = (Path(repo_ctx.root) / rel).read_text(encoding="utf-8", errors="replace")
            try:
                self.parse(repo_ctx, rel, text, b)
            except PARSE_ERRORS:
                continue  # malformed config: skip the file, never abort the scan
        return b.result()
