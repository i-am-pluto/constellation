"""Run a stored agent definition through the harness and record the run (agent_runs) and its transcript.

The definition supplies the limits (max turns, budget, model) and, when the caller has none, the system
prompt; the caller supplies the RunRequest (prompt, session, servers, tools). Callers: chat turns, onboarding
layer 2 and POST /api/agents/{key}/run.
"""

from __future__ import annotations

import asyncio
from typing import Any

from constellation.agent.run.exceptions import AgentDisabled, AgentNotFound
from constellation.agent.run.models import AgentRun
from constellation.agent.run.store import AgentStore, agent_key
from constellation.agent.harness.ports import EventCallback, HarnessRuntime
from constellation.agent.harness.models import RunEvent, RunRequest, RunResult, ToolRef
from constellation.agent.run.transcripts import PostgresTranscriptSink, truncate_text


def _transcript_row(event: RunEvent) -> tuple[str, dict] | None:
    """The transcript keeps finished text, tool calls and tool results; deltas would only repeat the text."""
    data = event.data
    if event.kind == "text":
        return "assistant", {"text": data.get("text", "")}
    if event.kind == "tool_use":
        name = str(ToolRef(data.get("server", ""), data.get("tool", "")))
        return "tool_use", {"name": name, "input": data.get("input")}
    if event.kind == "tool_result":
        return "tool_result", {"is_error": data.get("is_error"), "text": truncate_text(str(data.get("text", "")))}
    if event.kind == "error":
        return "error", data
    return None


async def run_agent(store: AgentStore, runtime: HarnessRuntime, key: str, request: RunRequest, *,
                    trigger: str = "manual", on_event: EventCallback | None = None) -> tuple[AgentRun, RunResult]:
    agent_def = _enabled_definition(store, key)
    request = request.model_copy(update={
        "system_prompt": request.system_prompt or agent_def.system_prompt,
        "max_turns": agent_def.max_turns, "max_budget_usd": agent_def.max_budget_usd,
        "model": request.model or agent_def.model})
    run = store.create_run(agent_key(agent_def), request.prompt[:2000], trigger)
    result = await _run_recorded(store, runtime, run.id, request, on_event)
    status, reason = _status_and_reason(agent_def, result)
    finished = store.finish_run(
        run.id, status=status, steps=result.turns, cost_usd=result.cost_usd,
        outcome={"ok": result.ok, "output": result.output, "session_id": result.session_id,
                 "error_code": result.error_code},
        reason=reason)
    return finished, result


def _enabled_definition(store: AgentStore, key: str) -> Any:
    agent_def = store.get_def(key)
    if agent_def is None:
        raise AgentNotFound(key)
    if not agent_def.enabled:
        raise AgentDisabled(key)
    return agent_def


async def _run_recorded(store: AgentStore, runtime: HarnessRuntime, run_id: str, request: RunRequest,
                        on_event: EventCallback | None) -> RunResult:
    """Run the request, writing its transcript. A cancelled run is closed as stopped and re-raised."""
    sink = PostgresTranscriptSink(store.database_url, run_id)
    sink.append("user", {"text": request.prompt})

    async def record(event: RunEvent) -> None:
        if (row := _transcript_row(event)) is not None:
            sink.append(*row)
        if on_event is not None:
            await on_event(event)

    if request.blocked_tools and not getattr(runtime, "blocks_tools", False):
        return RunResult(ok=False, error_code="harness_not_ready",
                         error=f"{runtime.name} cannot hide write tools, so it may not run with these connections")
    try:
        return await runtime.run(request, record)
    except asyncio.CancelledError:
        store.finish_run(run_id, status="failed", steps=0, cost_usd=None, outcome={"ok": False}, reason="stopped")
        raise
    except Exception as exc:  # a runtime failure is recorded, not raised
        return RunResult(ok=False, error=f"{type(exc).__name__}: {exc}", error_code="harness_failed")


def _status_and_reason(agent_def: Any, result: RunResult) -> tuple[str, str | None]:
    """The stored run status: capped when the runtime exceeded the agent's turn or budget cap."""
    if result.turns > agent_def.max_turns:
        return "capped", f"exceeded max_turns ({result.turns} > {agent_def.max_turns})"
    if (agent_def.max_budget_usd is not None and result.cost_usd is not None
            and result.cost_usd > agent_def.max_budget_usd):
        return "capped", f"exceeded max_budget_usd ({result.cost_usd} > {agent_def.max_budget_usd})"
    if result.ok:
        return "succeeded", None
    if result.error_code == "capped":
        return "capped", result.error or "the run hit a cap"
    return "failed", result.error or "the run reported a failure"
