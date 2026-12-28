"""Derive questions from the graph: missing required edges, doubtful facts and connectors that look like a
vendor. Locked facts never produce gap or confirm questions, and question ids are deterministic."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from constellation.integrations.connectors.catalog import subtype_names
from constellation.graph.model.models import Edge, EdgeType, Node, NodeType, edge_id
from constellation.graph.model.queries import low_confidence, nodes_missing_edge
from constellation.graph.model.service import GraphService
from constellation.workflows.questions.models import Question
from constellation.integrations.vendors.models import Vendor

_MAX_NAME = 120


def gap_questions(graph: GraphService, spec: dict[str, Any]) -> list[Question]:
    """One per required edge (completeness.json) a node is missing."""
    out: list[Question] = []
    for ntype, reqs in spec["node_types"].items():
        for req in reqs:
            edge_type = EdgeType(req["edge"])
            for node in nodes_missing_edge(graph.store, NodeType(ntype), edge_type,
                                           direction=req["direction"]):
                # a locked node (e.g. the user-named application) can still lack required edges
                out.append(_gap_question(graph, node, req))
    return out


def _gap_question(graph: GraphService, node: Node, req: dict[str, Any]) -> Question:
    proposed: dict[str, Any] = {"mode": "missing_edge", "edge_type": req["edge"],
                                "direction": req["direction"], "dst_type": req["dst_type"]}
    conf = 0.0
    cand = _suggest(graph, node, req)
    if cand is not None:
        proposed["dst"] = cand.id
        conf = cand.confidence
    text = req["text"].format(name=_clip(node.name))
    if cand is not None:
        text += f" Suggested: {_clip(cand.name)}."
    return Question(id=f"gap:{node.id}:{req['edge']}", group=f"{node.id}/{req['kind']}",
                    subject_id=node.id, text=text, proposed=proposed, confidence=conf)


def _suggest(graph: GraphService, node: Node, req: dict[str, Any]) -> Node | None:
    """A suggestion only when exactly one eligible connector of the category exists."""
    category = req.get("category")
    if not category:
        return None
    cands = [n for n in graph.list_nodes(type=NodeType.CONNECTOR)
             if n.props.get("category") == category]
    if len(cands) != 1:
        return None
    eid = edge_id(EdgeType(req["edge"]), node.id, cands[0].id)
    if graph.store.get_edge(eid, include_tombstoned=True) is not None:  # e.g. user rejected it before
        return None
    return cands[0]


def bind_questions(graph: GraphService, vendors: Sequence[Vendor]) -> list[Question]:
    """A connector naming a product but no vendor, when exactly one added vendor is that product. The link
    is only ever made by a person accepting."""
    known = [(v, subtype_names(v.subtype)) for v in vendors if v.subtype]
    if not known:
        return []
    out: list[Question] = []
    for node in graph.list_nodes(type=NodeType.CONNECTOR, limit=100_000):
        subtype = str(node.props.get("subtype") or "").lower()
        if not subtype or node.props.get("vendor_id"):
            continue
        matches = [v for v, names in known if subtype in names]
        if len(matches) != 1:
            continue
        vendor = matches[0]
        out.append(Question(
            id=f"bind:{node.id}:{vendor.id}", group=f"{node.id}/vendor", subject_id=node.id,
            text=f"Is connector {_clip(node.name)} your vendor {_clip(vendor.name)}?",
            proposed={"mode": "bind_vendor", "vendor_id": vendor.id}))
    return out


def confirm_questions(graph: GraphService, threshold: float) -> list[Question]:
    """One per unlocked fact below the confidence threshold."""
    nodes, edges = low_confidence(graph.store, below=threshold)
    return ([_confirm_node(n) for n in nodes if not n.locked]
            + [_confirm_edge(e) for e in edges if not e.locked])


def _confirm_node(n: Node) -> Question:
    return Question(
        id=f"confirm:{n.id}", group=f"{n.id}/facts", subject_id=n.id,
        text=f"Is {n.type} {_clip(n.name)} correct?",
        proposed={"mode": "confirm", "props": n.props}, confidence=n.confidence)


def _confirm_edge(e: Edge) -> Question:
    return Question(
        id=f"confirm:{e.id}", group=f"{_edge_owner(e)}/{_edge_kind(e)}", subject_id=e.id,
        text=f"Is it right that {e.src} {e.type} {e.dst}?",
        proposed={"mode": "confirm", "props": e.props}, confidence=e.confidence)


def _edge_owner(e: Edge) -> str:
    for end in (e.src, e.dst):
        if end.startswith("application:"):
            return end
    return e.src


def _edge_kind(e: Edge) -> str:
    return {"owned_by": "owners", "contains": "repositories", "deployed_as": "deployments"}.get(
        e.type, "connectors" if e.type in {
            "logs_in", "alerts_to", "tracked_in", "notifies_via", "costs_in"} else "facts")


def _clip(s: str) -> str:
    return s if len(s) <= _MAX_NAME else s[:_MAX_NAME - 1] + "…"
