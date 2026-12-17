"""ToolRegistrySDKRuntime: the older claude-agent-sdk runtime (in-process tools). Replaced by claude_sdk.py.

Caps are enforced in flight: AgentDef.max_turns / max_budget_usd go straight into ClaudeAgentOptions.
Turns and cost are read from the SDK ResultMessage and reported back, normalised so the agent
manager marks a capped run `capped`. Tools are exposed as an in-process MCP server; SDK built-in
tools are disabled so the agent only sees the registry.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from constellation.agents.models import AgentDef
from constellation.harness.base import RunResult, RunTask, SkillRef, ToolSpec
from constellation.harness.model_access import model_access
from constellation.harness.stub import cap_report
from constellation.harness.tools import ToolRegistry
from constellation.harness.transcripts import NullSink, TranscriptSink, truncate_text

SERVER_NAME = "constellation"


def build_system_prompt(agent_def: AgentDef, skills: Sequence[SkillRef]) -> str:
    parts = [agent_def.system_prompt]
    for s in skills:  # chain order is the caller's order: app -> category -> subtype
        p = Path(s.path)
        text = p.read_text(encoding="utf-8") if p.is_file() else ""
        if text.strip():
            parts.append(f"## Skill: {s.name}\n{text}")
    return "\n\n".join(parts)


class ToolRegistrySDKRuntime:
    def __init__(self, registry: ToolRegistry, *, default_model: str | None = None) -> None:
        self.registry, self.default_model = registry, default_model

    def _select(self, agent_def: AgentDef, tools: Sequence[ToolSpec]) -> ToolRegistry:
        names = [t.name for t in tools] or list(agent_def.tools) or self.registry.names()
        return self.registry.select(names)

    def build_options(self, agent_def: AgentDef, skills: Sequence[SkillRef], tools: Sequence[ToolSpec]) -> Any:
        from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server, tool

        selected = self._select(agent_def, tools)
        sdk_tools = []
        for spec in selected.specs():
            def make(name: str):
                async def handler(args: dict[str, Any]) -> dict[str, Any]:
                    out = await selected.acall(name, args)
                    return {"content": [{"type": "text", "text": json.dumps(out)}], "is_error": "error" in out}
                return handler
            sdk_tools.append(tool(spec.name, spec.description, spec.input_schema)(make(spec.name)))
        server = create_sdk_mcp_server(SERVER_NAME, tools=sdk_tools)
        return ClaudeAgentOptions(
            system_prompt=build_system_prompt(agent_def, skills),
            model=agent_def.model or self.default_model,
            max_turns=agent_def.max_turns,
            max_budget_usd=agent_def.max_budget_usd,
            mcp_servers={SERVER_NAME: server},
            tools=[],
            allowed_tools=[f"mcp__{SERVER_NAME}__{n}" for n in selected.names()],
            setting_sources=[],
            env=model_access().sdk_env(),
        )

    async def run(self, agent_def: AgentDef, task: RunTask, *, tools: Sequence[ToolSpec] = (),
                  skills: Sequence[SkillRef] = (), sink: TranscriptSink | None = None) -> RunResult:
        from claude_agent_sdk import (AssistantMessage, ResultMessage, TextBlock, ToolResultBlock, ToolUseBlock,
                                      UserMessage, query)

        sink = sink or NullSink()

        options = self.build_options(agent_def, skills, tools)
        prompt = task.instruction
        if task.context:
            prompt += "\n\nContext:\n" + json.dumps(task.context, default=str)
        sink.append("user", {"text": task.instruction})
        text: list[str] = []
        final: ResultMessage | None = None
        async for msg in query(prompt=prompt, options=options):
            if isinstance(msg, AssistantMessage):
                for b in msg.content:
                    if isinstance(b, TextBlock):
                        text.append(b.text)
                        sink.append("assistant", {"text": b.text})
                    elif isinstance(b, ToolUseBlock):
                        sink.append("tool_use", {"id": b.id, "name": b.name, "input": b.input})
            elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                for b in msg.content:
                    if isinstance(b, ToolResultBlock):
                        body = b.content if isinstance(b.content, str) else json.dumps(b.content, default=str)
                        sink.append("tool_result", {"tool_use_id": b.tool_use_id, "is_error": bool(b.is_error),
                                                    "text": truncate_text(body)})
            elif isinstance(msg, ResultMessage):
                final = msg
                sink.append("result", {"subtype": msg.subtype, "is_error": msg.is_error, "turns": msg.num_turns,
                                       "cost_usd": msg.total_cost_usd, "text": msg.result or ""})
        if final is None:
            return RunResult(ok=False, error="no result message from SDK")
        turns, cost = cap_report(final.num_turns, final.total_cost_usd, agent_def.max_turns,
                                 agent_def.max_budget_usd, final.subtype)
        capped = final.subtype in ("error_max_turns", "error_max_budget_usd")
        err = f"capped: {final.subtype}" if capped else (
            "; ".join(final.errors or []) or final.subtype if final.is_error else None)
        return RunResult(ok=not final.is_error and not capped, output=final.result or "\n".join(text),
                         turns=turns, cost_usd=cost, error=err, data={"subtype": final.subtype})
