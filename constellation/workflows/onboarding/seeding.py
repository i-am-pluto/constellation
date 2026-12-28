"""The facts a person states by naming a repository to onboard, and the guard against re-pointing them."""

from __future__ import annotations

import os

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType, user_source
from constellation.graph.model.service import GraphService
from constellation.graph.scanners.importer import canonical_slug


def ids_for(name: str) -> tuple[str, str]:
    slug = canonical_slug(name)
    return f"application:{slug}", f"repository:{slug}"


def check_scan_target(graph: GraphService, *, name: str, path: str) -> None:
    """Refuse a scan that would re-point an onboarded application at a different checkout (the chat agent picks
    the name, and seeding writes it as the person's locked fact)."""
    repo = graph.get_node(ids_for(name)[1])
    known = (repo.props or {}).get("path") if repo else None
    if known and os.path.realpath(known) != os.path.realpath(path):
        raise ValueError(f"{name!r} is already onboarded from {known}; pick another name for {path}")


def seed_graph(graph: GraphService, *, name: str, user: str, path: str | None, repo_url: str | None,
               aliases: list[str]) -> tuple[str, str]:
    """User-named Application (source user:<id>, confidence 1.0, locked), Repository and `contains` edge."""
    app_id, repo_id = ids_for(name)
    src = user_source(user)
    graph.upsert_node(Node(id=app_id, type=NodeType.APPLICATION, name=name, confidence=1.0, source=src,
                           locked=True, props={"aliases": sorted(set(aliases) - {app_id})}), actor=src)
    props = {k: v for k, v in (("path", path), ("remote_url", repo_url)) if v}
    graph.upsert_node(Node(id=repo_id, type=NodeType.REPOSITORY, name=name, props=props, confidence=1.0,
                           source=src, locked=True), actor=src)
    graph.upsert_edge(Edge(type=EdgeType.CONTAINS, src=repo_id, dst=app_id, confidence=1.0, source=src,
                           locked=True), actor=src)
    return app_id, repo_id
