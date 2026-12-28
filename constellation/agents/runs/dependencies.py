"""The agent store behind the agent routes."""

from __future__ import annotations

from fastapi import HTTPException

from constellation.agents.runs.builtin import ensure_builtins
from constellation.agents.runs.store import AgentStore
from constellation.shared.config import get_settings
from constellation.graph.model.migrate import run_migrations

_default_store: AgentStore | None = None


def get_agent_store() -> AgentStore:
    global _default_store
    if _default_store is None:
        url = get_settings().database_url
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        run_migrations(url)
        _default_store = AgentStore(url)
        ensure_builtins(_default_store)
    return _default_store
