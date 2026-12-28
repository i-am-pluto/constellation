"""What graph routes and pages depend on: the app's GraphService and who is writing."""

from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException, Request

from constellation.graph.model.models import Writer
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore

AGENT_TOKEN_ENV = "CONSTELLATION_AGENT_TOKEN"


def get_graph_service(request: Request) -> GraphService:
    """GraphService for this app. Cached on `app.state.graph_service`; built from DATABASE_URL.
    The app (not this module) must run migrations at startup."""
    svc = getattr(request.app.state, "graph_service", None)
    if svc is None:
        url = getattr(getattr(request.app.state, "settings", None), "database_url", None)
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        svc = request.app.state.graph_service = GraphService(PostgresGraphStore(url))
    return svc


def get_writer(x_user_id: str = Header(default="local"),
               x_agent_token: str | None = Header(default=None)) -> Writer:
    expected = os.environ.get(AGENT_TOKEN_ENV)
    trusted = bool(expected and x_agent_token and hmac.compare_digest(x_agent_token, expected))
    if x_agent_token and not trusted:
        raise HTTPException(403, "invalid agent token")
    return Writer(actor=f"user:{x_user_id}", trusted=trusted)
