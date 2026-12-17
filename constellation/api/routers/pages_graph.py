"""Graph canvas page. All data comes from /api/graph and /api/questions; this only renders the shell."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/graph", response_class=HTMLResponse)
def graph_page(request: Request, root: str | None = None, focus: str | None = None, depth: int = 1,
               min_conf: float = 0.0) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request, "graph.html", {"root": root, "focus": focus, "depth": depth, "min_conf": min_conf,
                                "active": "/graph"})
