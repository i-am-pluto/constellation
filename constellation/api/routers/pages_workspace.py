"""Onboarding workspace page: start form, conversation (SSE) and graph pane. All data comes from /api/sessions."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


def _repos_root() -> str:
    return os.path.realpath(os.environ.get("CONSTELLATION_REPOS_ROOT") or "/repos")


@router.get("/api/repos")
def list_repos() -> dict:
    """Directories directly under CONSTELLATION_REPOS_ROOT, names only (for the start form's datalist)."""
    root = _repos_root()
    try:
        names = sorted(e.name for e in os.scandir(root) if e.is_dir() and not e.name.startswith("."))
    except OSError:
        names = []
    return {"root": root, "repos": names}


@router.get("/onboard", response_class=HTMLResponse)
def onboard_page(request: Request, session: str | None = None) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request, "workspace/onboard.html", {"session": session or "", "active": "/onboard",
                                            "root_name": Path(_repos_root()).name or "repos"})
