"""Graph page: the shell for the shared graph view. All data comes from /api/graph, /api/types and /api/search."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/graph", response_class=HTMLResponse)
def graph_page(request: Request, root: str | None = None, focus: str | None = None,
               depth: int = Query(1, ge=0, le=6)) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request, "graph.html", {"root": root, "focus": focus, "depth": depth, "active": "/graph"})
