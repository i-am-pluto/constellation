"""Capped, manually triggered agent runner. No scheduler: callers are the API or other agents."""

from __future__ import annotations

import inspect
from collections.abc import Sequence

from constellation.agents.store import AgentRun, AgentStore, agent_key
from constellation.harness.base import ToolRegistryRuntime, RunTask, SkillRef, ToolSpec
from constellation.harness.transcripts import PostgresTranscriptSink


class AgentNotFound(LookupError):
    pass


class AgentDisabled(RuntimeError):
    pass


async def run_agent(
    store: AgentStore,
    runtime: ToolRegistryRuntime,
    key: str,
    task: RunTask,
    *,
    trigger: str = "manual",
    tools: Sequence[ToolSpec] = (),
    skills: Sequence[SkillRef] = (),
) -> AgentRun:
    agent_def = store.get_def(key)
    if agent_def is None:
        raise AgentNotFound(key)
    if not agent_def.enabled:
        raise AgentDisabled(key)
    run = store.create_run(agent_key(agent_def), task.instruction, trigger)
    extra = {}
    if "sink" in inspect.signature(runtime.run).parameters:  # runtimes that predate transcripts take no sink
        extra["sink"] = PostgresTranscriptSink(store.database_url, run.id)
    try:
        result = await runtime.run(agent_def, task, tools=tools, skills=skills, **extra)
    except Exception as e:  # runtime failure is recorded, not raised
        return store.finish_run(
            run.id, status="failed", steps=0, cost_usd=None, outcome={}, reason=f"{type(e).__name__}: {e}"
        )
    status, reason = ("succeeded", None) if result.ok else ("failed", result.error or "run reported failure")
    if result.turns > agent_def.max_turns:
        status, reason = "capped", f"steps {result.turns} exceeded max_turns {agent_def.max_turns}"
    elif (
        agent_def.max_budget_usd is not None
        and result.cost_usd is not None
        and result.cost_usd > agent_def.max_budget_usd
    ):
        status = "capped"
        reason = f"cost {result.cost_usd} exceeded max_budget_usd {agent_def.max_budget_usd}"
    return store.finish_run(
        run.id,
        status=status,
        steps=result.turns,
        cost_usd=result.cost_usd,
        outcome={"ok": result.ok, "output": result.output, "data": result.data},
        reason=reason,
    )
