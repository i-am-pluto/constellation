"""A deterministic harness runtime for tests and offline demos; it never calls a model.

Each run pops the next script from `scripts`. A script is a list of steps:

- `("delta", text)` streams a piece of the reply;
- `("tool", name, arguments)` calls a Constellation MCP tool with the run's token, exactly as the real
  transport would (through `tools_for` and the tool handler), and emits its `tool_use` / `tool_result`;
- `("sleep", seconds)` waits, so a test can stop a turn in the middle;
- `("fail", message[, error_code])` ends the run with a failure (`harness_failed` unless given).

It still goes through the real `RunRequest` and token crossing, so a test using it checks the same wiring
(what tools a run may see, where its proposals and questions land) as a real harness.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from constellation.agent.harness.ports import EventCallback
from constellation.agent.harness.models import Readiness, RunEvent, RunRequest, RunResult, ToolRef
from constellation.workflows.tools.models import RunContext, ToolCall
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.catalog import tools_for
from constellation.workflows.tools.run_tokens import RunTokens

Step = tuple[Any, ...]


class ScriptedRuntime:
    name = "scripted"
    model_label = "claude"
    blocks_tools = True

    def __init__(self, tokens: RunTokens, services: Any, scripts: list[list[Step]] | None = None,
                 ready: bool = True) -> None:
        self.tokens, self.services, self.ready = tokens, services, ready
        self.scripts: list[list[Step]] = [list(s) for s in (scripts or [])]
        self.requests: list[RunRequest] = []
        self.tool_results: list[Any] = []

    def readiness(self) -> Readiness:
        return Readiness(ok=self.ready, mode="scripted",
                         message="ok" if self.ready else "Claude Code is not logged in: run `claude` once.")

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult:
        self.requests.append(request)
        emit = on_event or _noop
        token = request.mcp_servers["constellation"]["headers"]["Authorization"].split()[1]
        context = self.tokens.resolve(token)
        text: list[str] = []
        for n, step in enumerate(self.scripts.pop(0)):
            if step[0] == "delta":
                text.append(step[1])
                await emit(RunEvent(kind="text_delta", data={"text": step[1]}))
            elif step[0] == "tool":
                _, name, args = step
                await self._call_tool(request, context, f"t{n}", name, args, emit)
            elif step[0] == "sleep":
                await asyncio.sleep(step[1])
            elif step[0] == "fail":
                return RunResult(ok=False, error=step[1],
                                 error_code=step[2] if len(step) > 2 else "harness_failed")
            else:
                raise ValueError(f"unknown scripted step {step[0]!r}")
        if text:
            await emit(RunEvent(kind="text", data={"text": "".join(text)}))
        return RunResult(ok=True, output="".join(text), turns=1, session_id=request.session_id or "session-1")

    async def _call_tool(self, request: RunRequest, context: RunContext, call_id: str, name: str,
                         args: dict[str, Any], emit: EventCallback) -> None:
        assert ToolRef("constellation", name) in request.allowed_tools, name
        await emit(RunEvent(kind="tool_use", data={
            "id": call_id, "server": "constellation", "tool": name, "input": args}))
        tool = next(t for t in tools_for(context) if t.name == name)
        try:
            result, is_error = tool.handler(ToolCall(self.services, context, args)), False
        except ToolFailure as exc:
            result, is_error = str(exc), True
        self.tool_results.append(result)
        await emit(RunEvent(kind="tool_result", data={
            "tool_use_id": call_id, "is_error": is_error, "text": json.dumps(result)}))


async def _noop(_event: RunEvent) -> None:
    return None
