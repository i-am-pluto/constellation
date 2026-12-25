"""Loops: list, pause, run now, delete, and read their reports. Creating and changing one happens in chat."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel

from constellation.loops.store import Loop, LoopStore

router = APIRouter(tags=["loops"])


def _store(request: Request) -> LoopStore:
    services = getattr(request.app.state, "tool_services", None)
    if services is None or services.loops is None:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return services.loops


def _loop(request: Request, loop_id: str) -> Loop:
    loop = _store(request).get(loop_id)
    if loop is None:
        raise HTTPException(404, "loop not found")
    return loop


def _view(loop: Loop) -> dict[str, Any]:
    return {**loop.model_dump(mode="json"), "when": loop.schedule.words()}


class Enabled(BaseModel):
    enabled: bool


class RunNow(BaseModel):
    """Empty; requiring a JSON body keeps another site's plain form from starting runs."""


@router.get("/api/loops")
def list_loops(request: Request):
    return [_view(loop) for loop in _store(request).list()]


@router.patch("/api/loops/{loop_id}")
def set_enabled(loop_id: str, body: Enabled, request: Request):
    _loop(request, loop_id)
    return _view(_store(request).set_enabled(loop_id, body.enabled))


@router.post("/api/loops/{loop_id}/run", status_code=202)
async def run_now(loop_id: str, body: RunNow, request: Request):
    _loop(request, loop_id)
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        raise HTTPException(503, "the scheduler is not running")
    if not scheduler.run_now(loop_id):
        raise HTTPException(409, "this loop is already running")
    return {"started": loop_id}


@router.delete("/api/loops/{loop_id}", status_code=204)
def delete_loop(loop_id: str, request: Request) -> Response:
    if not _store(request).delete(loop_id):
        raise HTTPException(404, "loop not found")
    return Response(status_code=204)


@router.get("/api/loops/reports/{report_id}.md")
def download(report_id: str, request: Request) -> PlainTextResponse:
    report = _store(request).report(report_id)
    if report is None:
        raise HTTPException(404, "report not found")
    name = f"{report.loop_id}-{report.created_at:%Y%m%d-%H%M}.md"
    return PlainTextResponse(report.markdown, media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _when(value: Any) -> str:
    return f"{value.astimezone():%Y-%m-%d %H:%M}" if value else "-"


def _row(loop: Loop) -> dict[str, Any]:
    return {"loop": loop, "when": loop.schedule.words(), "last": _when(loop.last_run_at),
            "next": _when(loop.next_run_at) if loop.enabled else "paused",
            "state": "running" if loop.running else loop.last_status or "not run yet"}


@router.get("/loops", response_class=HTMLResponse)
def loops_page(request: Request) -> HTMLResponse:
    rows = [_row(loop) for loop in _store(request).list()]
    return request.app.state.templates.TemplateResponse(request, "loops/list.html", {"rows": rows, "active": "/loops"})


@router.get("/loops/{loop_id}", response_class=HTMLResponse)
def loop_page(loop_id: str, request: Request) -> HTMLResponse:
    loop = _loop(request, loop_id)
    reports = [{"index": i, "report": r, "time": _when(r.created_at)}
               for i, r in enumerate(_store(request).reports(loop_id), 1)]
    return request.app.state.templates.TemplateResponse(
        request, "loops/detail.html", {**_row(loop), "reports": reports, "active": "/loops"})
