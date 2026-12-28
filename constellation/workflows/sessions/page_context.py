"""What the job templates show: times, layer rows, the event timeline and transcript blocks."""

from __future__ import annotations

import json
from datetime import timezone
from typing import Any

from constellation.shared.redaction import scrub_obj
from constellation.workflows.sessions.models import Job

PREVIEW_CHARS = 300


def format_minute(dt: Any) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "-"


def format_utc(dt: Any) -> str:
    if not dt:
        return "-"
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def status_tone(status: str) -> str:
    return {"failed": "danger", "completed": "ok", "partial": "info"}.get(status, "")


def event_summary(typ: str, p: dict[str, Any]) -> str:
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


def step_rows(job: Job, events: list[Any] | None = None) -> list[dict[str, Any]]:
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
                    "tone": status_tone({"succeeded": "completed"}.get(status, status)),
                    "counts": ", ".join(f"{k}={v}" for k, v in counts.items()), "error": s.error,
                    "error_code": s.error_code})
    return out


def agent_run_id(job: Job) -> str | None:
    if len(job.steps) > 1:
        rid = job.steps[1].counts.get("agent_run_id")
        return str(rid) if rid else None
    return None


def transcript_block(row: dict[str, Any]) -> dict[str, Any]:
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
