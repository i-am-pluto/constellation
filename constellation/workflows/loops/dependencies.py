"""The app's loop store, and the loop a route names."""

from __future__ import annotations

from fastapi import HTTPException, Request

from constellation.workflows.loops.models import Loop
from constellation.workflows.loops.store import LoopStore


def loop_store(request: Request) -> LoopStore:
    services = getattr(request.app.state, "tool_services", None)
    if services is None or services.loops is None:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return services.loops


def find_loop(request: Request, loop_id: str) -> Loop:
    loop = loop_store(request).get(loop_id)
    if loop is None:
        raise HTTPException(404, "loop not found")
    return loop
