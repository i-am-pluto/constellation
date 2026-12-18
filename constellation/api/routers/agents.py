"""Agent manager routes. Dependencies are overridable via app.dependency_overrides."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from constellation.agents.builtin import ensure_builtins
from constellation.agents.models import AgentDef
from constellation.agents.runner import AgentDisabled, AgentNotFound, run_agent
from constellation.agents.store import AgentRun, AgentStore, agent_key
from constellation.config import get_settings
from constellation.harness.base import HarnessRuntime, RunRequest

router = APIRouter(prefix="/api/agents", tags=["agents"])

_default_store: AgentStore | None = None


def get_agent_store() -> AgentStore:
    global _default_store
    if _default_store is None:
        url = get_settings().database_url
        if not url:
            raise HTTPException(503, "DATABASE_URL is not configured")
        from constellation.graph.migrate import run_migrations

        run_migrations(url)
        _default_store = AgentStore(url)
        ensure_builtins(_default_store)
    return _default_store


def get_harness_runtime(request: Request) -> HarnessRuntime:
    """The runtime the app was built with (`CONSTELLATION_HARNESS`), or 503 when no app supplied one."""
    runtime = getattr(request.app.state, "harness_runtime", None)
    if runtime is None:
        raise HTTPException(503, "no harness runtime configured")
    return runtime


class RunRequestBody(BaseModel):
    instruction: str | None = None
    prompt: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None


@router.get("")
def list_agents(store: AgentStore = Depends(get_agent_store)) -> list[AgentDef]:
    return store.list_defs()


@router.post("", status_code=201)
def create_agent(agent_def: AgentDef, store: AgentStore = Depends(get_agent_store)) -> AgentDef:
    if store.get_def(agent_key(agent_def)) is not None:
        raise HTTPException(409, "agent already exists")
    return store.save_def(agent_def)


# Declared before /{key}/run so "runs" is never taken as a key.
@router.get("/runs/{run_id}")
def get_run(run_id: str, store: AgentStore = Depends(get_agent_store)) -> AgentRun:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.post("/{key}/run")
async def run(
    key: str,
    body: RunRequestBody,
    store: AgentStore = Depends(get_agent_store),
    runtime: HarnessRuntime = Depends(get_harness_runtime),
) -> AgentRun:
    prompt = (body.prompt if body.prompt is not None else body.instruction or "").strip()
    if not prompt:
        raise HTTPException(422, "prompt or instruction is required")
    try:
        run_record, _result = await run_agent(
            store, runtime, key, RunRequest(system_prompt="", prompt=prompt), trigger="api")
    except AgentNotFound:
        raise HTTPException(404, "agent not found")
    except AgentDisabled:
        raise HTTPException(409, "agent is disabled")
    return run_record
