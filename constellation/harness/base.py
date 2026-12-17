"""The harness interface: what Constellation asks an agent runtime to do, and what it gets back.

Two runtimes implement `HarnessRuntime`: `ClaudeCodeRuntime` (the `claude` CLI with its own login) and
`ToolRegistrySDKRuntime` (claude-agent-sdk with API credentials). Both receive a `RunRequest` that already says
everything a run may use (MCP servers, vendor plugin directories, which tools are allowed) and both report
progress as the same `RunEvent`s, so the chat and onboarding code never care which one is running.

`ToolRegistryRuntime` is the older interface (in-process tools, no streaming) still used by onboarding and chat
until they move to `HarnessRuntime`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from constellation.agents.models import AgentDef

# Claude's MCP server config: {"type": "http", "url": ..., "headers": {...}} or
# {"type": "stdio", "command": ..., "args": [...], "env": {...}}.
McpServerConfig = dict[str, Any]


class RunRequest(BaseModel):
    """One agent run: the prompt, the session to continue, and exactly what the agent may use."""

    system_prompt: str
    prompt: str
    session_id: str | None = None  # None: start a new session (the runtime picks an id)
    resume: bool = False  # True: continue `session_id`, keeping the earlier conversation
    mcp_servers: dict[str, McpServerConfig] = Field(default_factory=dict)
    plugin_dirs: list[Path] = Field(default_factory=list)  # vendor plugins whose skills the agent may load
    allowed_tools: list[str] = Field(default_factory=list)  # e.g. "mcp__constellation__search_graph"
    disallowed_tools: list[str] = Field(default_factory=list)  # hidden from the agent entirely (vendor writes)
    model: str | None = None
    max_turns: int = 30
    max_budget_usd: float | None = None


EventKind = Literal["text_delta", "text", "tool_use", "tool_result", "result", "error"]


class RunEvent(BaseModel):
    """Progress of a run, streamed while it happens.

    text_delta {text}: a piece of the reply as it is written. text {text}: a finished block of reply text.
    tool_use {id, name, input}. tool_result {tool_use_id, is_error, text}. result {subtype, is_error, turns,
    cost_usd, text, session_id}. error {code, message}.
    """

    kind: EventKind
    data: dict[str, Any] = Field(default_factory=dict)


EventCallback = Callable[[RunEvent], Awaitable[None]]


class Readiness(BaseModel):
    """Whether a runtime can run right now, and if not, one sentence on how to fix it."""

    ok: bool
    mode: str
    message: str


class RunResult(BaseModel):
    ok: bool
    output: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    turns: int = 0
    cost_usd: float | None = None
    error: str | None = None
    session_id: str | None = None
    # harness_not_ready | harness_failed | capped | model_error; None when ok
    error_code: str | None = None


class HarnessRuntime(Protocol):
    name: str

    def readiness(self) -> Readiness: ...

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult: ...


# ------------------------------------------------------------------ older interface (being replaced)

class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)


class SkillRef(BaseModel):
    name: str
    path: str  # SKILL.md path


class RunTask(BaseModel):
    """What the agent is asked to do: free text plus structured context (node ids and so on)."""

    instruction: str
    context: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None  # board Task node id, if any


class ToolRegistryRuntime(Protocol):
    async def run(
        self,
        agent_def: AgentDef,
        task: RunTask,
        *,
        tools: Sequence[ToolSpec] = (),
        skills: Sequence[SkillRef] = (),
    ) -> RunResult: ...
