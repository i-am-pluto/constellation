"""Loops API: list, pause, run now, delete, and download a report. Creating and changing one happens in chat."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response

from constellation.workflows.loops.dependencies import find_loop, loop_store
from constellation.workflows.loops.models import Loop
from constellation.workflows.loops.schemas import Enabled, RunNow

router = APIRouter(tags=["loops"])


def _view(loop: Loop) -> dict[str, Any]:
    return {**loop.model_dump(mode="json"), "when": loop.schedule.words()}


@router.get("/api/loops")
def list_loops(request: Request):
    return [_view(loop) for loop in loop_store(request).list()]


@router.patch("/api/loops/{loop_id}")
def set_enabled(loop_id: str, body: Enabled, request: Request):
    find_loop(request, loop_id)
    return _view(loop_store(request).set_enabled(loop_id, body.enabled))


@router.post("/api/loops/{loop_id}/run", status_code=202)
async def run_now(loop_id: str, body: RunNow, request: Request):
    find_loop(request, loop_id)
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        raise HTTPException(503, "the scheduler is not running")
    if not scheduler.run_now(loop_id):
        raise HTTPException(409, "this loop is already running")
    return {"started": loop_id}


@router.delete("/api/loops/{loop_id}", status_code=204)
def delete_loop(loop_id: str, request: Request) -> Response:
    if not loop_store(request).delete(loop_id):
        raise HTTPException(404, "loop not found")
    return Response(status_code=204)


@router.get("/api/loops/reports/{report_id}.md")
def download(report_id: str, request: Request) -> PlainTextResponse:
    report = loop_store(request).report(report_id)
    if report is None:
        raise HTTPException(404, "report not found")
    name = f"{report.loop_id}-{report.created_at:%Y%m%d-%H%M}.md"
    return PlainTextResponse(report.markdown, media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
