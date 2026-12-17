"""Server-rendered application pages: list with confidence/gap summary, and per-application detail."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from constellation.api.routers.graph import LOW_CONFIDENCE, get_graph_service, get_registry
from constellation.connectors.registry import Registry, RegistryError
from constellation.config import get_settings
from constellation.graph.models import Edge, EdgeType, Node, NodeType
from constellation.graph.service import GraphService
from constellation.harness.onboarding.jobs import JobStore

router = APIRouter()

CONNECTOR_EDGES = (EdgeType.LOGS_IN, EdgeType.ALERTS_TO, EdgeType.TRACKED_IN, EdgeType.COSTS_IN,
                   EdgeType.OBSERVED_IN, EdgeType.DOCUMENTED_IN, EdgeType.NOTIFIES_VIA)


def _ts(m: Node | Edge) -> str:
    return m.last_verified_at.strftime("%Y-%m-%d %H:%M")


def _live(items: list[Any]) -> list[Any]:
    return [i for i in items if not i.tombstoned]


def _item(edge: Edge, other: Node) -> dict[str, Any]:
    conf = min(edge.confidence, other.confidence)
    return {"name": other.name, "id": other.id, "relation": edge.type.value, "scope": edge.props,
            "confidence": conf, "low": conf < LOW_CONFIDENCE, "last_verified": _ts(edge)}


def get_app_jobs() -> JobStore | None:
    """Job store for the latest-session block; None when no database is configured. Tests override this."""
    url = get_settings().database_url
    return JobStore(url) if url else None


def _verification(node: Node, reg: Registry) -> dict[str, Any] | None:
    """For a connector node: None when its plugin is verified, else the badge tooltip text."""
    cat, sub = node.props.get("category"), node.props.get("subtype")
    try:
        info = reg.plugin(str(cat), str(sub)).as_data()
    except RegistryError:
        return {"notes": f"plugin {cat}/{sub} is not installed, so it cannot be verified"}
    return None if info["verified"] else {"notes": info["verification_notes"] or "not verified"}


def app_view(svc: GraphService, app: Node, reg: Registry | None = None) -> dict[str, Any]:
    out = _live(svc.list_edges(src=app.id, limit=5000))
    inc = _live(svc.list_edges(dst=app.id, limit=5000))
    cache: dict[str, Node | None] = {}

    def node(i: str) -> Node | None:
        if i not in cache:
            n = svc.get_node(i)
            cache[i] = n if n is not None and not n.tombstoned else None
        return cache[i]

    def items(edges: list[Edge], types: tuple[EdgeType, ...], end: str) -> list[dict[str, Any]]:
        res = []
        for e in edges:
            other = node(getattr(e, end))
            if e.type in types and other is not None:
                it = _item(e, other)
                if reg is not None and other.type == NodeType.CONNECTOR:
                    it["unverified"] = _verification(other, reg)
                res.append(it)
        return res

    repositories = items([e for e in inc if e.type == EdgeType.CONTAINS], (EdgeType.CONTAINS,), "src")
    owners = items(out, (EdgeType.OWNED_BY,), "dst")
    deployments = items(out, (EdgeType.DEPLOYED_AS,), "dst")
    connectors = items(out, CONNECTOR_EDGES, "dst")
    have = {c["relation"] for c in connectors}
    gaps = [g for g, ok in (("repository", repositories), ("owner", owners), ("deployment", deployments),
                            ("logs connector", EdgeType.LOGS_IN.value in have),
                            ("alerting connector", EdgeType.ALERTS_TO.value in have)) if not ok]
    rows = repositories + owners + deployments + connectors
    confs = [app.confidence] + [r["confidence"] for r in rows]
    stamps = [app.last_verified_at] + [e.last_verified_at for e in out + inc]
    return {"app": {"id": app.id, "name": app.name, "confidence": app.confidence,
                    "low": app.confidence < LOW_CONFIDENCE, "last_verified": _ts(app)},
            "repositories": repositories, "owners": owners, "deployments": deployments,
            "connectors": connectors, "gaps": gaps, "avg_confidence": sum(confs) / len(confs),
            "low_count": sum(c < LOW_CONFIDENCE for c in confs),
            "newest_verified": max(stamps).strftime("%Y-%m-%d %H:%M")}


def _render(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, {**ctx, "active": "/apps"},
                                                        status_code=status)


@router.get("/apps", response_class=HTMLResponse)
def apps_list(request: Request, svc: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    try:
        apps = []
        for n in sorted(_live(svc.list_nodes(type=NodeType.APPLICATION, limit=5000)), key=lambda n: n.name):
            v = app_view(svc, n)
            apps.append({"id": n.id, "name": n.name, "avg_confidence": v["avg_confidence"],
                         "low_count": v["low_count"], "gap_count": len(v["gaps"]), "gaps": v["gaps"],
                         "last_verified": v["newest_verified"]})
    except Exception:
        return _render(request, "apps/list.html", {"apps": [], "error": True}, 503)
    return _render(request, "apps/list.html", {"apps": apps, "error": False})


@router.get("/fragments/apps/session", response_class=HTMLResponse)
def app_session(request: Request, app_id: str, jobs: JobStore | None = Depends(get_app_jobs)) -> HTMLResponse:
    """Latest onboarding session for an application, loaded by htmx into the detail page."""
    job, error = None, jobs is None
    if jobs is not None:
        try:
            found = jobs.list(application_id=app_id, limit=1)
            job = found[0] if found else None
        except Exception:
            error = True
    return _render(request, "apps/_session.html", {"job": job, "error": error, "app_id": app_id})


@router.get("/apps/{app_id:path}", response_class=HTMLResponse)
def app_detail(app_id: str, request: Request, svc: GraphService = Depends(get_graph_service),
               reg: Registry = Depends(get_registry)) -> HTMLResponse:
    try:
        node = svc.get_node(app_id)
        if node is None or node.type != NodeType.APPLICATION or node.tombstoned:
            node, view = None, {}
        else:
            view = app_view(svc, node, reg)
    except Exception:
        return _render(request, "apps/detail.html", {"error": True, "app_id": app_id}, 503)
    if node is None:
        return _render(request, "apps/detail.html", {"error": False, "missing": True, "app_id": app_id}, 404)
    return _render(request, "apps/detail.html", {**view, "error": False, "missing": False, "app_id": app_id})
