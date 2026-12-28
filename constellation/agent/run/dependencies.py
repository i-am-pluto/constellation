"""The agent store behind the agent routes."""

from __future__ import annotations

from fastapi import HTTPException, Request

from constellation.agent.run.store import AgentStore


def get_agent_store(request: Request) -> AgentStore:
    """The store the app was built with, or 503 when it has no database."""
    store = getattr(request.app.state, "agents", None)
    if store is None:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return store
