"""The loops list and one loop's reports."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from constellation.workflows.loops.dependencies import find_loop, loop_store
from constellation.workflows.loops.models import Loop

router = APIRouter(tags=["loops"])


def _when(value: Any) -> str:
    return f"{value.astimezone():%Y-%m-%d %H:%M}" if value else "-"


def _row(loop: Loop) -> dict[str, Any]:
    return {"loop": loop, "when": loop.schedule.words(), "last": _when(loop.last_run_at),
            "next": _when(loop.next_run_at) if loop.enabled else "paused",
            "state": "running" if loop.running else loop.last_status or "not run yet"}


@router.get("/loops", response_class=HTMLResponse)
def loops_page(request: Request) -> HTMLResponse:
    rows = [_row(loop) for loop in loop_store(request).list()]
    return request.app.state.templates.TemplateResponse(request, "loops/list.html", {"rows": rows, "active": "/loops"})


@router.get("/loops/{loop_id}", response_class=HTMLResponse)
def loop_page(loop_id: str, request: Request) -> HTMLResponse:
    loop = find_loop(request, loop_id)
    reports = [{"index": i, "report": r, "time": _when(r.created_at)}
               for i, r in enumerate(loop_store(request).reports(loop_id), 1)]
    return request.app.state.templates.TemplateResponse(
        request, "loops/detail.html", {**_row(loop), "reports": reports, "active": "/loops"})
