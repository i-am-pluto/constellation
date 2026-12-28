"""ClaudeSDKRuntime: runs the agent through claude-agent-sdk with API credentials (see model_access.py).

It takes the same RunRequest as ClaudeCodeRuntime and applies the same isolation (no user settings, only the
given MCP servers, built-in tools off except Skill, vendor writes hidden). The SDK's typed messages are turned
back into the stream-json dict shape so StreamMapper produces identical RunEvents in both modes.
"""

from __future__ import annotations

import dataclasses
import os
import tempfile
import uuid
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ResultMessage, StreamEvent, SystemMessage,
                              TextBlock, ToolResultBlock, ToolUseBlock, UserMessage, query)

from constellation.shared.config import is_server_secret
from constellation.agent.harness.ports import EventCallback
from constellation.agent.harness.models import ModelAccess, Readiness, RunRequest, RunResult
from constellation.agent.harness.mcp_config import write_mcp_config
from constellation.agent.harness.model_access import model_access
from constellation.agent.harness.stream import SESSION_NOT_FOUND, StreamMapper, mark_session_missing, mcp_name

MODE = "claude-sdk"


def _block(block: Any) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {"type": "text", "text": block.text}
    if isinstance(block, ToolUseBlock):
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    if isinstance(block, ToolResultBlock):
        return {"type": "tool_result", "tool_use_id": block.tool_use_id, "content": block.content,
                "is_error": bool(block.is_error)}
    return {"type": "other"}  # thinking and server-side blocks are not reported


def as_stream_message(message: Any) -> dict[str, Any] | None:
    """The stream-json dict the CLI would have printed for this SDK message (None for ones we ignore)."""
    if isinstance(message, StreamEvent):
        return {"type": "stream_event", "event": message.event, "session_id": message.session_id}
    if isinstance(message, SystemMessage):
        return {"type": "system", "subtype": message.subtype, **(message.data or {})}
    if isinstance(message, AssistantMessage):
        return {"type": "assistant", "message": {"content": [_block(b) for b in message.content]}}
    if isinstance(message, UserMessage):
        content = message.content if isinstance(message.content, str) else [_block(b) for b in message.content]
        return {"type": "user", "message": {"content": content}}
    if isinstance(message, ResultMessage):
        return {"type": "result", **dataclasses.asdict(message)}
    return None


class ClaudeSDKRuntime:
    name = MODE
    model_label = "claude"
    blocks_tools = True

    def __init__(self, access: Callable[[], ModelAccess] = model_access) -> None:
        self.access = access

    def readiness(self) -> Readiness:
        access = self.access()
        return Readiness(ok=access.ok, mode=MODE, message=access.message)

    def options(self, request: RunRequest, session_id: str, workdir: str) -> ClaudeAgentOptions:
        return ClaudeAgentOptions(
            system_prompt=request.system_prompt,
            model=request.model,
            max_turns=request.max_turns,
            max_budget_usd=request.max_budget_usd,
            mcp_servers=write_mcp_config(workdir, request.mcp_servers),  # a path: the SDK puts a dict on argv
            strict_mcp_config=True,
            tools=["Skill"],
            allowed_tools=[*map(mcp_name, request.allowed_tools), "Skill"],
            disallowed_tools=list(map(mcp_name, request.blocked_tools)),
            setting_sources=["project", "local"],
            plugins=[{"type": "local", "path": str(d)} for d in request.skill_dirs],
            include_partial_messages=True,
            resume=session_id if request.resume else None,
            session_id=None if request.resume else session_id,
            env=self._env(),
            cwd=workdir,
        )

    def _env(self) -> dict[str, str]:
        # The SDK always starts from os.environ; blanking the server's secrets is the only way to keep them out.
        return {**{k: "" for k in os.environ if is_server_secret(k)}, **self.access().sdk_env()}

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult:
        ready = self.readiness()
        if not ready.ok:
            return RunResult(ok=False, error=ready.message, error_code="harness_not_ready")
        session_id = request.session_id or str(uuid.uuid4())
        mapper = StreamMapper()
        with tempfile.TemporaryDirectory(prefix="constellation-run-") as workdir:
            try:
                async for message in query(prompt=request.prompt,
                                           options=self.options(request, session_id, workdir)):
                    raw = as_stream_message(message)
                    if raw is None:
                        continue
                    for event in mapper.events(raw):
                        if on_event is not None:
                            await on_event(event)
            except Exception as exc:
                if SESSION_NOT_FOUND not in str(exc):
                    raise
                return mark_session_missing(RunResult(ok=False, error=str(exc), session_id=session_id))
        result = mapper.result()
        if result.session_id is None:
            result.session_id = session_id
        return mark_session_missing(result)
