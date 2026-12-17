"""Connectors page: every category and plugin with its verification status and how many applications use it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from constellation.api.routers.graph import get_graph_service, get_registry
from constellation.connectors.registry import Registry
from constellation.graph.models import NodeType
from constellation.graph.service import GraphService

router = APIRouter()


def _usage(svc: GraphService) -> dict[tuple[str, str], int]:
    """Applications with an edge to a connector node, counted per (category, subtype)."""
    apps: dict[tuple[str, str], set[str]] = {}
    for node in svc.list_nodes(type=NodeType.CONNECTOR, limit=5000):
        if node.tombstoned:
            continue
        key = (str(node.props.get("category", "")), str(node.props.get("subtype", "")))
        for edge in svc.list_edges(dst=node.id, limit=5000):
            if not edge.tombstoned and edge.src.startswith("application:"):
                apps.setdefault(key, set()).add(edge.src)
    return {k: len(v) for k, v in apps.items()}


def connectors_view(reg: Registry, svc: GraphService) -> dict[str, Any]:
    usage = _usage(svc)
    plugins = [p.as_data() for p in reg.plugins()]
    groups = []
    for cat in reg.categories():
        rows = [{"subtype": p["subtype"], "verified": p["verified"], "checked_on": p["checked_on"],
                 "notes": p["verification_notes"], "apps": usage.get((cat.name, p["subtype"]), 0)}
                for p in plugins if p["category"] == cat.name]
        groups.append({"name": cat.name, "rows": rows})
    return {"groups": groups, "plugin_count": len(plugins),
            "any_unverified": any(not p["verified"] for p in plugins), "load_errors": list(reg.errors)}


def _render(request: Request, template: str, reg: Registry, svc: GraphService) -> HTMLResponse:
    try:
        ctx = connectors_view(reg, svc)
        status = 200
    except Exception:
        ctx, status = {"failed": True}, 503
    return request.app.state.templates.TemplateResponse(request, template, {**ctx, "active": "/connectors"},
                                                        status_code=status)


@router.get("/connectors", response_class=HTMLResponse)
def connectors_page(request: Request, reg: Registry = Depends(get_registry),
                    svc: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    return _render(request, "connectors/index.html", reg, svc)


@router.get("/connectors/table", response_class=HTMLResponse)
def connectors_table(request: Request, reg: Registry = Depends(get_registry),
                     svc: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    return _render(request, "connectors/_body.html", reg, svc)
