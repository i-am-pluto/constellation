"""Run transcript route: the scrubbed, ordered record of one agent run."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from constellation.agents.store import AgentStore
from constellation.api.routers.agents import get_agent_store
from constellation.harness.transcripts import list_transcript

router = APIRouter(prefix="/api/agents", tags=["transcripts"])


class TranscriptRow(BaseModel):
    seq: int
    role: str
    content: Any
    created_at: datetime


@router.get("/runs/{run_id}/transcript")
def get_transcript(run_id: str, store: AgentStore = Depends(get_agent_store)) -> list[TranscriptRow]:
    if store.get_run(run_id) is None:
        raise HTTPException(404, "run not found")
    return [TranscriptRow(**r) for r in list_transcript(store.database_url, run_id)]
