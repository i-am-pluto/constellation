"""Graph API: nodes, edges, graph view, application neighborhood, connector registry (read-only).

All graph access goes through `GraphService` obtained from the `get_graph_service` dependency
(override it in tests with `app.dependency_overrides`). API writes are user writes (confidence 1.0,
locked, always win) unless the caller presents the trusted agent token header and a `source`.
"""

from __future__ import annotations

import hmac
import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError

from constellation.connectors.registry import Registry, default_registry
from constellation.graph.models import Edge, Node, NodeType
from constellation.graph.service import GraphService, GraphValidationError

router = APIRouter()

LOW_CONFIDENCE = 0.7
AGENT_TOKEN_ENV = "CONSTELLATION_AGENT_TOKEN"


# ------------------------------------------------------------------ dependencies

def get_graph_service(request: Request) -> GraphService:
    """GraphService for this app. Cached on `app.state.graph_service`; built from DATABASE_URL.
    The app (not this router) must run migrations at startup."""
    svc = getattr(request.app.state, "graph_service", None)
    if svc is None:
        url = getattr(getattr(request.app.state, "settings", None), "database_url", None)
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        from constellation.graph.store import PostgresGraphStore

        svc = request.app.state.graph_service = GraphService(PostgresGraphStore(url))
    return svc


def get_registry() -> Registry:
    return default_registry()


class Writer(BaseModel):
    actor: str
    trusted: bool  # trusted agent: may write with its own (non-user) source


def get_writer(x_user_id: str = Header(default="local"),
               x_agent_token: str | None = Header(default=None)) -> Writer:
    expected = os.environ.get(AGENT_TOKEN_ENV)
    trusted = bool(expected and x_agent_token and hmac.compare_digest(x_agent_token, expected))
    if x_agent_token and not trusted:
        raise HTTPException(403, "invalid agent token")
    return Writer(actor=f"user:{x_user_id}", trusted=trusted)


def _resolve_source(writer: Writer, source: str | None) -> str:
    if source is None or source == writer.actor:
        return writer.actor
    if not writer.trusted:
        raise HTTPException(403, "setting `source` requires a trusted agent token")
    return source


# ------------------------------------------------------------------ request models

class NodeCreate(BaseModel):
    id: str
    type: str
    name: str
    props: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)  # user writes force 1.0
    source: str | None = None  # trusted agents only
    last_verified_at: datetime | None = None


class NodePatch(BaseModel):
    name: str | None = None
    props: dict[str, Any] | None = None  # merged into existing props
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None


class EdgeCreate(BaseModel):
    type: str
    src: str
    dst: str
    props: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None
    last_verified_at: datetime | None = None


class ConnectionInfoBody(BaseModel):
    text: str = Field(max_length=20_000)


class EdgePatch(BaseModel):
    props: dict[str, Any] | None = None  # merged into existing props
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source: str | None = None


# ------------------------------------------------------------------ helpers

def _build(cls: type[Node] | type[Edge], **kw: Any) -> Any:
    try:
        return cls(**kw)
    except (ValidationError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


def _meta(writer: Writer, body: Any, existing_conf: float | None = None) -> dict[str, Any]:
    source = _resolve_source(writer, body.source)
    conf = body.confidence if body.confidence is not None else (existing_conf if existing_conf is not None else 1.0)
    kw: dict[str, Any] = {"source": source, "confidence": conf}
    if getattr(body, "last_verified_at", None):
        kw["last_verified_at"] = body.last_verified_at
    return kw


def _write(fn: Any, obj: Node | Edge, actor: str) -> Node | Edge:
    try:
        return fn(obj, actor=actor)
    except GraphValidationError as e:
        raise HTTPException(422, str(e)) from e


# ------------------------------------------------------------------ nodes

@router.get("/api/nodes", response_model=list[Node])
def list_nodes(type: NodeType | None = None, min_conf: float = Query(0.0, ge=0, le=1),
               limit: int = Query(1000, ge=1, le=5000), offset: int = Query(0, ge=0),
               svc: GraphService = Depends(get_graph_service)) -> list[Node]:
    return svc.list_nodes(type=type, min_conf=min_conf, limit=limit, offset=offset)


@router.post("/api/nodes", response_model=Node, status_code=201)
def create_node(body: NodeCreate, writer: Writer = Depends(get_writer),
                svc: GraphService = Depends(get_graph_service)) -> Node:
    node = _build(Node, id=body.id, type=body.type, name=body.name, props=body.props, **_meta(writer, body))
    return _write(svc.upsert_node, node, writer.actor)  # type: ignore[return-value]


@router.get("/api/nodes/{node_id:path}", response_model=Node)
def get_node(node_id: str, svc: GraphService = Depends(get_graph_service)) -> Node:
    node = svc.get_node(node_id)
    if node is None:
        raise HTTPException(404, f"node {node_id!r} not found")
    return node


@router.patch("/api/nodes/{node_id:path}", response_model=Node)
def patch_node(node_id: str, body: NodePatch, writer: Writer = Depends(get_writer),
               svc: GraphService = Depends(get_graph_service)) -> Node:
    cur = svc.get_node(node_id)
    if cur is None:
        raise HTTPException(404, f"node {node_id!r} not found")
    node = _build(Node, id=cur.id, type=cur.type, name=body.name or cur.name,
                  props={**cur.props, **(body.props or {})}, **_meta(writer, body, cur.confidence))
    return _write(svc.upsert_node, node, writer.actor)  # type: ignore[return-value]


@router.delete("/api/nodes/{node_id:path}", response_model=Node)
def delete_node(node_id: str, writer: Writer = Depends(get_writer),
                svc: GraphService = Depends(get_graph_service)) -> Node:
    """Tombstones (never hard deletes). Returns the stored node."""
    try:
        svc.delete_node(node_id, actor=writer.actor)
    except KeyError:
        raise HTTPException(404, f"node {node_id!r} not found") from None
    return svc.store.get_node(node_id, include_tombstoned=True)


# ------------------------------------------------------------------ edges

@router.get("/api/edges", response_model=list[Edge])
def list_edges(type: EdgeType | None = None, src: str | None = None, dst: str | None = None,
               min_conf: float = Query(0.0, ge=0, le=1), limit: int = Query(1000, ge=1, le=5000),
               offset: int = Query(0, ge=0), svc: GraphService = Depends(get_graph_service)) -> list[Edge]:
    return svc.list_edges(type=type, src=src, dst=dst, min_conf=min_conf, limit=limit, offset=offset)


@router.post("/api/edges", response_model=Edge, status_code=201)
def create_edge(body: EdgeCreate, writer: Writer = Depends(get_writer),
                svc: GraphService = Depends(get_graph_service)) -> Edge:
    edge = _build(Edge, type=body.type, src=body.src, dst=body.dst, props=body.props, **_meta(writer, body))
    return _write(svc.upsert_edge, edge, writer.actor)  # type: ignore[return-value]


@router.get("/api/edges/{edge_id:path}", response_model=Edge)
def get_edge(edge_id: str, svc: GraphService = Depends(get_graph_service)) -> Edge:
    edge = svc.get_edge(edge_id)
    if edge is None:
        raise HTTPException(404, f"edge {edge_id!r} not found")
    return edge


@router.patch("/api/edges/{edge_id:path}/connection-info", response_model=Edge)
def set_connection_info(edge_id: str, body: ConnectionInfoBody, writer: Writer = Depends(get_writer),
                        svc: GraphService = Depends(get_graph_service)) -> Edge:
    """Replace the note that tells the agent how this application uses the tool at the other end of the edge."""
    try:
        return svc.set_connection_info(edge_id, body.text, actor=writer.actor)
    except KeyError:
        raise HTTPException(404, f"edge {edge_id!r} not found") from None


@router.patch("/api/edges/{edge_id:path}", response_model=Edge)
def patch_edge(edge_id: str, body: EdgePatch, writer: Writer = Depends(get_writer),
               svc: GraphService = Depends(get_graph_service)) -> Edge:
    cur = svc.get_edge(edge_id)
    if cur is None:
        raise HTTPException(404, f"edge {edge_id!r} not found")
    edge = _build(Edge, type=cur.type, src=cur.src, dst=cur.dst,
                  props={**cur.props, **(body.props or {})}, **_meta(writer, body, cur.confidence))
    return _write(svc.upsert_edge, edge, writer.actor)  # type: ignore[return-value]


@router.delete("/api/edges/{edge_id:path}", response_model=Edge)
def delete_edge(edge_id: str, writer: Writer = Depends(get_writer),
                svc: GraphService = Depends(get_graph_service)) -> Edge:
    try:
        svc.delete_edge(edge_id, actor=writer.actor)
    except KeyError:
        raise HTTPException(404, f"edge {edge_id!r} not found") from None
    return svc.store.get_edge(edge_id, include_tombstoned=True)


# ------------------------------------------------------------------ graph / neighborhood

def _flags(m: Node | Edge) -> dict[str, Any]:
    # NB: `source`/`target` on an edge element are Cytoscape endpoints, so provenance is `provenance`.
    return {"confidence": m.confidence, "provenance": m.source, "last_verified_at": m.last_verified_at,
            "locked": m.locked, "tombstoned": m.tombstoned, "low_confidence": m.confidence < LOW_CONFIDENCE,
            "props": m.props}


def to_cytoscape(nodes: list[Node], edges: list[Edge]) -> dict[str, list[dict[str, Any]]]:
    ids = {n.id for n in nodes}
    return {
        "nodes": [{"data": {"id": n.id, "label": n.name, "type": n.type, **_flags(n)}} for n in nodes],
        "edges": [{"data": {"id": e.id, "source": e.src, "target": e.dst, "type": e.type, **_flags(e)}}
                  for e in edges if e.src in ids and e.dst in ids],
    }


@router.get("/api/graph")
def get_graph(root: str | None = None, depth: int = Query(1, ge=0, le=6),
              min_conf: float = Query(0.0, ge=0, le=1), limit: int = Query(2000, ge=1, le=10000),
              svc: GraphService = Depends(get_graph_service)) -> dict[str, list[dict[str, Any]]]:
    """Cytoscape elements. With `root`: subgraph around it; without: the whole live graph (capped)."""
    if root:
        if svc.get_node(root) is None:
            raise HTTPException(404, f"node {root!r} not found")
        sg = svc.subgraph(root, depth=depth, min_conf=min_conf)
        return to_cytoscape(sg.nodes, sg.edges)
    nodes = svc.list_nodes(min_conf=min_conf, limit=limit)
    edges = svc.list_edges(min_conf=min_conf, limit=limit)
    return to_cytoscape(nodes, edges)


@router.get("/api/applications/{app_id:path}/neighborhood")
def application_neighborhood(app_id: str, depth: int = Query(1, ge=0, le=6),
                             min_conf: float = Query(0.0, ge=0, le=1),
                             svc: GraphService = Depends(get_graph_service)) -> dict[str, list[dict[str, Any]]]:
    node = svc.get_node(app_id)
    if node is None or node.type != NodeType.APPLICATION:
        raise HTTPException(404, f"application {app_id!r} not found")
    sg = svc.subgraph(app_id, depth=depth, min_conf=min_conf)
    return to_cytoscape(sg.nodes, sg.edges)


@router.get("/api/types")
def types(svc: GraphService = Depends(get_graph_service)) -> dict[str, Any]:
    """Every node type and edge type, with the vendor category each edge type leads to."""
    return svc.type_registry().model_dump()


@router.get("/api/search")
def search(q: str, type: str | None = None, limit: int = Query(25, ge=1, le=100),
           svc: GraphService = Depends(get_graph_service)) -> list[dict[str, Any]]:
    """Nodes whose name or id contains `q`, best matches first."""
    return [{"id": n.id, "type": n.type, "name": n.name, "confidence": n.confidence}
            for n in svc.search(q, type=type, limit=limit)]


@router.get("/api/edge-types")
def edge_types(svc: GraphService = Depends(get_graph_service)) -> list[dict[str, Any]]:
    """Edge-type registry as stored in the edge_types / edge_type_pairs tables (read-only)."""
    with svc.store.connect() as conn:
        types = conn.execute("SELECT name, description FROM edge_types ORDER BY name").fetchall()
        pairs = conn.execute("SELECT edge_type, src_type, dst_type FROM edge_type_pairs"
                             " ORDER BY edge_type, src_type, dst_type").fetchall()
    return [{"name": t["name"], "description": t["description"],
             "allowed": [{"src": p["src_type"], "dst": p["dst_type"]} for p in pairs if p["edge_type"] == t["name"]]}
            for t in types]


# ------------------------------------------------------------------ connector registry (read-only)

@router.get("/api/connectors/categories")
def connector_categories(reg: Registry = Depends(get_registry)) -> list[dict[str, Any]]:
    return [c.as_data() for c in reg.categories()]


@router.get("/api/connectors/plugins")
def connector_plugins(category: str | None = None, reg: Registry = Depends(get_registry)) -> list[dict[str, Any]]:
    return [p.as_data() for p in reg.plugins(category)]
