"""How applications talk to each other.

A link is two edges through an `interface` node: the sender `sends_to` it and the receiver `receives_from` it.
People and the agent add links from chat; `link_calls` adds the ones the scanned code states outright.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from constellation.graph.model.models import Edge, Node, scanner_source

KINDS = ("http", "queue", "topic", "event", "table", "library")
DEPENDENCY_KINDS = {"http", "library", "table"}  # the sender cannot work without the receiver
EDGE_TYPES = ("sends_to", "receives_from")
SCANNER = scanner_source("links")
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|fixtures|e2e)(/|$)|\.(test|spec)\.")


def interface_id(kind: str, name: str) -> str:
    return f"interface:{kind}:{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'unnamed'}"


def add_link(graph: Any, sender: str, receiver: str, kind: str, name: str, *, source: str, confidence: float,
             how: str = "", evidence_from: list[str] | None = None, evidence_to: list[str] | None = None,
             locked: bool = False) -> str:
    """Write one link; returns the interface node id. HTTP APIs belong to their receiver, so the id names it."""
    for app in (sender, receiver):
        node = graph.get_node(app)
        if node is None or node.type != "application" or node.tombstoned:
            raise ValueError(f"no application {app!r}")
    if sender == receiver:
        raise ValueError("an application cannot be linked to itself")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    owner = receiver.split(":", 1)[1] + " " if kind == "http" else ""
    node_id = interface_id(kind, owner + name)
    meta = {"source": source, "confidence": confidence, "locked": locked}
    graph.upsert_node(Node(id=node_id, type="interface", name=name, props={"kind": kind}, **meta), actor=source)
    for type_, app, evidence in (("sends_to", sender, evidence_from), ("receives_from", receiver, evidence_to)):
        props = {"evidence": list(evidence)} if evidence else {}
        graph.upsert_edge(Edge(type=type_, src=app, dst=node_id, props=props, connection_info=how, **meta),
                          actor=source)
    if kind in DEPENDENCY_KINDS:
        graph.upsert_edge(Edge(type="depends_on", src=sender, dst=receiver, props={"via": node_id}, **meta),
                          actor=source)
    return node_id


def peers(graph: Any, app_id: str) -> list[dict[str, Any]]:
    """The other ends of the application's interfaces. `direction` is what this application does."""
    out = []
    for edge, interface in graph.neighbors(app_id, edge_types=list(EDGE_TYPES), direction="out"):
        if edge.tombstoned or interface.tombstoned:
            continue
        other_type = "receives_from" if edge.type == "sends_to" else "sends_to"
        for theirs, other in graph.neighbors(interface.id, edge_types=[other_type], direction="in"):
            if theirs.tombstoned or other.tombstoned or other.id == app_id:
                continue
            out.append({"app_id": other.id, "app": other.name, "direction": str(edge.type),
                        "interface": interface.name, "interface_id": interface.id,
                        "kind": interface.props.get("kind", ""), "edge_id": edge.id, "their_edge_id": theirs.id,
                        "connection_info": edge.connection_info, "evidence": edge.props.get("evidence", []),
                        "their_evidence": theirs.props.get("evidence", []),
                        "confidence": min(edge.confidence, theirs.confidence)})
    return sorted(out, key=lambda p: (p["app"], p["interface_id"]))


def neighbour_apps(graph: Any, app_id: str) -> list[str]:
    """Applications one hop away: through an interface, or a dependency in either direction."""
    found = {p["app_id"] for p in peers(graph, app_id)}
    for edge, other in graph.neighbors(app_id, edge_types=["depends_on"]):
        if not edge.tombstoned and other.type == "application" and not other.tombstoned:
            found.add(other.id)
    return sorted(found - {app_id})


# ------------------------------------------------------------------ what the code says

def _apps(graph: Any) -> list[Any]:
    return [n for n in graph.list_nodes(type="application", limit=5000) if not n.tombstoned]


def _repo_apps(graph: Any) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for edge in graph.list_edges(type="contains", limit=5000):
        if not edge.tombstoned and edge.dst.startswith("application:"):
            found.setdefault(edge.src, []).append(edge.dst)
    return found


def _caller(path: str, repo_id: str, apps: list[str]) -> str | None:
    """Which of a repository's applications a file belongs to: a directory of that name, else the repo's own."""
    for app in apps:
        if app.split(":", 1)[1] in PurePosixPath(path).parts[:-1]:
            return app
    own = "application:" + repo_id.split(":", 1)[1]
    return own if own in apps else (apps[0] if len(apps) == 1 else None)


def outbound_calls(graph: Any) -> list[dict[str, Any]]:
    """Every HTTP call the scanners saw outside tests, with the application that makes it and, when its URL
    names another application as the host, that application. A path alone never links: every app has /health."""
    apps = _apps(graph)
    hosts = {alias.lower(): a.id for a in apps for alias in [a.name, *a.props.get("aliases", [])]}
    calls = []
    for repo_id, contained in _repo_apps(graph).items():
        for fact in graph.store.list_code_facts(repo_id, kind="http_call"):
            path = fact.path or ""
            caller = _caller(path, repo_id, contained)
            if caller is None or TEST_PATH.search(path):
                continue
            url = str(fact.props.get("url", ""))
            host = (urlsplit(url.replace("{}", "x")).hostname or "") if "://" in url else ""
            target = hosts.get(host.lower())
            calls.append({"app_id": caller, "url": url, "method": fact.props.get("method", ""),
                          "at": f"{path}:{fact.props.get('line', 0)}",
                          "linked_to": target if target != caller else None})
    return calls


def link_calls(graph: Any) -> int:
    """Draw the links the code states outright. Safe to run again; returns how many applications pairs matched."""
    found: dict[tuple[str, str], list[str]] = {}
    for call in outbound_calls(graph):
        if call["linked_to"]:
            found.setdefault((call["app_id"], call["linked_to"]), []).append(call["at"])
    for (sender, receiver), evidence in found.items():
        add_link(graph, sender, receiver, "http", "API", source=SCANNER, confidence=0.7,
                 evidence_from=sorted(evidence)[:20])
    return len(found)
