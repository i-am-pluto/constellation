"""Agent definition: stored as data and run on demand with turn and budget caps. There are no schedulers."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AgentDef(BaseModel):
    id: str  # "agent:<key>" when stored; plain key allowed in code
    name: str
    description: str = ""
    system_prompt: str
    skills: list[str] = Field(default_factory=list)  # skill names/paths, advisory
    tools: list[str] = Field(default_factory=list)  # tool names from the harness tool registry
    model: str | None = None
    max_turns: int = Field(default=20, ge=1)
    max_budget_usd: float | None = Field(default=None, ge=0)
    enabled: bool = True


class AgentRun(BaseModel):
    id: str
    agent_key: str
    status: str  # running | succeeded | failed | capped
    trigger: str = "manual"
    instruction: str = ""
    steps: int = 0
    cost_usd: float | None = None
    outcome: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
