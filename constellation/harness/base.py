"""Harness contracts (T00). Runtime implementation (claude-agent-sdk) is T40."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import BaseModel, Field

from constellation.agents.models import AgentDef


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)


class SkillRef(BaseModel):
    name: str
    path: str  # SKILL.md path; loaded in chain order app -> category -> subtype


class RunTask(BaseModel):
    """What the agent is asked to do. Free text plus structured context (node ids etc.)."""

    instruction: str
    context: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None  # board Task node id, if any


class RunResult(BaseModel):
    ok: bool
    output: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    turns: int = 0
    cost_usd: float | None = None
    error: str | None = None


class HarnessRuntime(Protocol):
    async def run(
        self,
        agent_def: AgentDef,
        task: RunTask,
        *,
        tools: Sequence[ToolSpec] = (),
        skills: Sequence[SkillRef] = (),
    ) -> RunResult: ...
