"""Agent manager routes and the transcript of a run. Dependencies are overridable via app.dependency_overrides."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from constellation.agents.runs.dependencies import get_agent_store
from constellation.agents.runs.exceptions import AgentDisabled, AgentNotFound
from constellation.agents.runs.models import AgentDef, AgentRun
from constellation.agents.runs.runner import run_agent
from constellation.agents.runs.schemas import RunRequestBody, TranscriptRow
from constellation.agents.runs.store import AgentStore, agent_key
from constellation.harness.runtime.dependencies import get_harness_runtime
from constellation.harness.runtime.models import RunRequest
from constellation.harness.runtime.ports import HarnessRuntime
from constellation.harness.runtime.transcripts import list_transcript

router = APIRouter(prefix="/api/agents", tags=["agents"])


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


@router.get("/runs/{run_id}/transcript")
def get_transcript(run_id: str, store: AgentStore = Depends(get_agent_store)) -> list[TranscriptRow]:
    if store.get_run(run_id) is None:
        raise HTTPException(404, "run not found")
    return [TranscriptRow(**r) for r in list_transcript(store.database_url, run_id)]
