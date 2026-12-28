"""Server-rendered job pages: list of sessions and a per-job page with layers, event timeline and transcript."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from constellation.workflows.sessions.dependencies import TranscriptReader, get_page_jobs, get_transcript_reader
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.page_context import (agent_run_id, event_summary, format_minute, format_utc,
                                                 status_tone, step_rows, transcript_block)

router = APIRouter()


def _render(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, {**ctx, "active": "/jobs"},
                                                        status_code=status)


@router.get("/jobs", response_class=HTMLResponse)
def jobs_list(request: Request, jobs: JobStore | None = Depends(get_page_jobs)) -> HTMLResponse:
    try:
        if jobs is None:
            raise RuntimeError("no database")
        rows = [{"id": j.id, "status": j.status, "tone": status_tone(j.status), "application": j.subject_id or "-",
                 "started": format_minute(j.created_at)} for j in jobs.list(limit=100)]
    except Exception:
        return _render(request, "jobs/list.html", {"jobs": [], "error": True}, 503)
    return _render(request, "jobs/list.html", {"jobs": rows, "error": False})


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(job_id: str, request: Request, jobs: JobStore | None = Depends(get_page_jobs)) -> HTMLResponse:
    try:
        if jobs is None:
            raise RuntimeError("no database")
        job = jobs.get(job_id)
        events = jobs.events.list_after(job_id, 0) if job is not None and jobs.events is not None else []
    except Exception:
        return _render(request, "jobs/detail.html", {"error": True, "job_id": job_id}, 503)
    if job is None:
        return _render(request, "jobs/detail.html", {"error": False, "missing": True, "job_id": job_id}, 404)
    timeline = [{"seq": e.seq, "time": format_utc(e.created_at),
                 "type": e.type.value if hasattr(e.type, "value") else str(e.type),
                 "summary": event_summary(e.type.value if hasattr(e.type, "value") else str(e.type), e.payload)}
                for e in events]
    return _render(request, "jobs/detail.html", {
        "error": False, "missing": False, "job_id": job_id, "job": job, "tone": status_tone(job.status),
        "steps": step_rows(job, events), "timeline": timeline, "run_id": agent_run_id(job),
        "layer2_skipped": len(job.steps) > 1 and job.steps[1].status == "skipped",
        "started": format_minute(job.created_at), "updated": format_minute(job.updated_at)})


@router.get("/fragments/jobs/{job_id}/transcript", response_class=HTMLResponse)
def job_transcript(job_id: str, request: Request, jobs: JobStore | None = Depends(get_page_jobs),
                   reader: TranscriptReader | None = Depends(get_transcript_reader)) -> HTMLResponse:
    ctx: dict[str, Any] = {"error": False, "run_id": None, "blocks": [], "layer2_skipped": False}
    try:
        if jobs is None or reader is None:
            raise RuntimeError("no database")
        job = jobs.get(job_id)
        if job is not None:
            ctx["run_id"] = agent_run_id(job)
            ctx["layer2_skipped"] = len(job.steps) > 1 and job.steps[1].status == "skipped"
            if ctx["run_id"]:
                ctx["blocks"] = [transcript_block(r) for r in reader(ctx["run_id"])]
    except Exception:
        ctx["error"] = True
    return _render(request, "jobs/_transcript.html", ctx)
