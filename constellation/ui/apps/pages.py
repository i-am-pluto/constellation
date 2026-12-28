"""Server-rendered application pages: list with confidence/gap summary, and per-application detail."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from constellation.ui.apps.dependencies import get_app_jobs
from constellation.ui.apps.page_context import app_view, live_only
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.models import NodeType
from constellation.graph.model.service import GraphService
from constellation.workflows.sessions.jobs import JobStore

router = APIRouter()


def _render(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, {**ctx, "active": "/apps"},
                                                        status_code=status)


@router.get("/apps", response_class=HTMLResponse)
def apps_list(request: Request, svc: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    try:
        apps = []
        for n in sorted(live_only(svc.list_nodes(type=NodeType.APPLICATION, limit=5000)), key=lambda n: n.name):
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
def app_detail(app_id: str, request: Request, svc: GraphService = Depends(get_graph_service)) -> HTMLResponse:
    try:
        node = svc.get_node(app_id)
        if node is None or node.type != NodeType.APPLICATION or node.tombstoned:
            node, view = None, {}
        else:
            view = app_view(svc, node)
    except Exception:
        return _render(request, "apps/detail.html", {"error": True, "app_id": app_id}, 503)
    if node is None:
        return _render(request, "apps/detail.html", {"error": False, "missing": True, "app_id": app_id}, 404)
    return _render(request, "apps/detail.html", {**view, "error": False, "missing": False, "app_id": app_id})
