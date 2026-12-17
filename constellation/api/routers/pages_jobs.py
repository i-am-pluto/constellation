"""Server-rendered job pages: list of sessions and a per-job page with layers, event timeline and transcript."""

from __future__ import annotations

import json
from datetime import timezone
from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from constellation.config import get_settings
from constellation.connectors.scrub import scrub_obj
from constellation.harness.onboarding.jobs import Job, JobStore
from constellation.harness.transcripts import list_transcript

router = APIRouter()

PREVIEW_CHARS = 300
TranscriptReader = Callable[[str], list[dict[str, Any]]]


def get_page_jobs() -> JobStore | None:
    """Job store with an event log; None when no database is configured. Tests override this."""
    url = get_settings().database_url
    if not url:
        return None
    from constellation.sessions.store import PostgresEventLog

    return JobStore(url, events=PostgresEventLog(url))


def get_transcript_reader() -> TranscriptReader | None:
    """Reads run transcript rows (same data as GET /api/agents/runs/{id}/transcript). Tests override this."""
    url = get_settings().database_url
    return (lambda run_id: list_transcript(url, run_id)) if url else None


def _render(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, name, {**ctx, "active": "/jobs"},
                                                        status_code=status)


def _when(dt: Any) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "-"


def _utc(dt: Any) -> str:
    if not dt:
        return "-"
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _tone(status: str) -> str:
    return {"failed": "danger", "completed": "ok", "partial": "info"}.get(status, "")


def _summary(typ: str, p: dict[str, Any]) -> str:
    if typ == "state":
        return f"job is {p.get('status')}"
    if typ == "layer":
        counts = ", ".join(f"{k}={v}" for k, v in (p.get("counts") or {}).items())
        return f"{p.get('name')}: {p.get('status')}" + (f" ({counts})" if counts else "")
    if typ == "message":
        return str(p.get("text", ""))
    if typ == "tool":
        return f"{p.get('name')}: {p.get('summary')}"
    if typ == "question":
        return f"[{p.get('kind')}] {p.get('text')}"
    if typ == "answer":
        return f"{p.get('question_id')}: {p.get('action')}"
    if typ == "graph_change":
        return f"{p.get('action')} {p.get('target_kind')} {p.get('target_id')} (confidence {p.get('confidence')})"
    if typ == "error":
        return f"{p.get('code')}: {p.get('message')}"
    return json.dumps(p, default=str)


def _step_view(job: Job, events: list[Any] | None = None) -> list[dict[str, Any]]:
    """Layer rows. Layer events are the record of what happened, so they win over a stale step row; a layer that
    is still `running` or `pending` on a job that has stopped is shown as such, not as live."""
    latest: dict[str, dict[str, Any]] = {}
    for e in events or []:
        typ = e.type.value if hasattr(e.type, "value") else str(e.type)
        if typ == "layer" and e.payload.get("name"):
            latest[str(e.payload["name"])] = e.payload
    out = []
    for s in job.steps:
        ev = latest.get(s.name)
        status = str(ev.get("status") or s.status) if ev else s.status
        merged = {**(ev.get("counts") or {}), **s.counts} if ev else dict(s.counts)
        counts = {k: v for k, v in merged.items() if k != "agent_run_id"}
        if job.status == "interrupted" and status == "running":
            status = "interrupted"
        elif job.status in ("completed", "partial", "failed") and status == "pending":
            status = "not run"
        out.append({"name": s.name, "status": status,
                    "tone": _tone({"succeeded": "completed"}.get(status, status)),
                    "counts": ", ".join(f"{k}={v}" for k, v in counts.items()), "error": s.error,
                    "error_code": s.error_code})
    return out


def _run_id(job: Job) -> str | None:
    if len(job.steps) > 1:
        rid = job.steps[1].counts.get("agent_run_id")
        return str(rid) if rid else None
    return None


def _block(row: dict[str, Any]) -> dict[str, Any]:
    role = row["role"]
    c = scrub_obj(row["content"]) if isinstance(row["content"], dict) else {"text": str(row["content"])}
    b: dict[str, Any] = {"seq": row["seq"], "role": role, "label": role.replace("_", " "), "error": False}
    if role == "tool_use":
        b["label"] = f"tool use: {c.get('name')}"
        b["body"] = json.dumps(c.get("input"), indent=2, default=str, sort_keys=True)
    else:
        b["body"] = str(c.get("text", "")) if c.get("text") is not None else json.dumps(c, indent=2, default=str)
        b["error"] = bool(c.get("is_error"))
    b["preview"] = b["body"][:PREVIEW_CHARS] if role == "tool_result" and len(b["body"]) > PREVIEW_CHARS else None
    return b


@router.get("/jobs", response_class=HTMLResponse)
def jobs_list(request: Request, jobs: JobStore | None = Depends(get_page_jobs)) -> HTMLResponse:
    try:
        if jobs is None:
            raise RuntimeError("no database")
        rows = [{"id": j.id, "status": j.status, "tone": _tone(j.status), "application": j.subject_id or "-",
                 "started": _when(j.created_at)} for j in jobs.list(limit=100)]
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
    timeline = [{"seq": e.seq, "time": _utc(e.created_at),
                 "type": e.type.value if hasattr(e.type, "value") else str(e.type),
                 "summary": _summary(e.type.value if hasattr(e.type, "value") else str(e.type), e.payload)}
                for e in events]
    return _render(request, "jobs/detail.html", {
        "error": False, "missing": False, "job_id": job_id, "job": job, "tone": _tone(job.status),
        "steps": _step_view(job, events), "timeline": timeline, "run_id": _run_id(job),
        "layer2_skipped": len(job.steps) > 1 and job.steps[1].status == "skipped",
        "started": _when(job.created_at), "updated": _when(job.updated_at)})


@router.get("/fragments/jobs/{job_id}/transcript", response_class=HTMLResponse)
def job_transcript(job_id: str, request: Request, jobs: JobStore | None = Depends(get_page_jobs),
                   reader: TranscriptReader | None = Depends(get_transcript_reader)) -> HTMLResponse:
    ctx: dict[str, Any] = {"error": False, "run_id": None, "blocks": [], "layer2_skipped": False}
    try:
        if jobs is None or reader is None:
            raise RuntimeError("no database")
        job = jobs.get(job_id)
        if job is not None:
            ctx["run_id"] = _run_id(job)
            ctx["layer2_skipped"] = len(job.steps) > 1 and job.steps[1].status == "skipped"
            if ctx["run_id"]:
                ctx["blocks"] = [_block(r) for r in reader(ctx["run_id"])]
    except Exception:
        ctx["error"] = True
    return _render(request, "jobs/_transcript.html", ctx)
