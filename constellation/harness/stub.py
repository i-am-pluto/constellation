"""Deterministic scripted runtime for tests (T40). Never calls a model."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field

from constellation.agents.models import AgentDef
from constellation.harness.base import RunResult, RunTask, SkillRef, ToolSpec
from constellation.harness.tools import ToolRegistry
from constellation.harness.transcripts import NullSink, TranscriptSink, truncate_text


class StubStep(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    cost_usd: float = 0.0  # simulated cost of this turn


def cap_report(turns: int, cost: float | None, max_turns: int, max_budget_usd: float | None,
               subtype: str | None) -> tuple[int, float | None]:
    """Report numbers so the agent manager's `>` checks mark a run capped when a cap stopped it."""
    if subtype == "error_max_turns":
        turns = max(turns, max_turns + 1)
    if subtype == "error_max_budget_usd" and max_budget_usd is not None:
        cost = max(cost or 0.0, math.nextafter(max_budget_usd, math.inf))
    return turns, cost


class StubRuntime:
    """Each step is one turn. Enforces max_turns / max_budget_usd like the real SDK does."""

    def __init__(self, registry: ToolRegistry, steps: Sequence[StubStep] = (), output: str = "done") -> None:
        self.registry, self.steps, self.output = registry, list(steps), output
        self.calls: list[dict[str, Any]] = []
        self.last_tools: list[str] = []

    async def run(self, agent_def: AgentDef, task: RunTask, *, tools: Sequence[ToolSpec] = (),
                  skills: Sequence[SkillRef] = (), sink: TranscriptSink | None = None) -> RunResult:
        sink = sink or NullSink()
        sink.append("user", {"text": task.instruction})
        names = [t.name for t in tools] or list(agent_def.tools) or self.registry.names()
        allowed = self.registry.select(names)
        self.last_tools = allowed.names()
        turns, cost, subtype = 0, 0.0, None
        for step in self.steps:
            if turns >= agent_def.max_turns:
                subtype = "error_max_turns"
                break
            turns += 1
            cost += step.cost_usd
            out = allowed.call(step.tool, step.args)
            self.calls.append({"tool": step.tool, "args": step.args, **out})
            sink.append("tool_use", {"id": f"stub-{turns}", "name": step.tool, "input": step.args})
            sink.append("tool_result", {"tool_use_id": f"stub-{turns}", "is_error": "error" in out,
                                        "text": truncate_text(json.dumps(out, default=str))})
            if agent_def.max_budget_usd is not None and cost > agent_def.max_budget_usd:
                subtype = "error_max_budget_usd"
                break
        turns, report_cost = cap_report(turns, cost, agent_def.max_turns, agent_def.max_budget_usd, subtype)
        sink.append("result", {"subtype": subtype or "success", "is_error": bool(subtype), "turns": turns,
                               "cost_usd": cost, "text": "" if subtype else self.output})
        if subtype:
            return RunResult(ok=False, turns=turns, cost_usd=report_cost, error=f"capped: {subtype}",
                             data={"calls": self.calls})
        return RunResult(ok=True, output=self.output, turns=turns, cost_usd=cost, data={"calls": self.calls})
