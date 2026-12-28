"""The tool catalog: every tool Constellation offers an agent, and which runs may see it.

A tool is a `ToolDef`: a name, a description the model reads, a JSON schema for its arguments, whether it only
reads, and a handler. Which tools a run sees depends on its RunContext (for example only onboarding runs may
record facts, and only chat turns may propose changes). Handlers raise `ToolFailure` with a sentence the model
can act on; everything they return is redacted before it leaves the server.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from constellation.redaction import scrub
from constellation.tools.run_tokens import RunContext


CONSTELLATION_SERVER = "constellation"  # the MCP server name of these tools in a run
CONSTELLATION_SERVER_PREFIX = f"mcp__{CONSTELLATION_SERVER}__"  # how the harness names them: mcp__constellation__x


def short_tool_name(name: str) -> str:
    """mcp__constellation__search_graph -> search_graph; vendor tools keep their server: notion/search."""
    if name.startswith(CONSTELLATION_SERVER_PREFIX):
        return name.removeprefix(CONSTELLATION_SERVER_PREFIX)
    if name.startswith("mcp__"):
        server, _, tool = name.removeprefix("mcp__").partition("__")
        return f"{server}/{tool}"
    return name


def call_summary(tool_input: Any) -> str:
    """One short line of what a tool was asked, never its output."""
    if not isinstance(tool_input, dict) or not tool_input:
        return ""
    parts = [f"{k}={json.dumps(v)[:60]}" for k, v in list(tool_input.items())[:3]]
    return scrub(", ".join(parts))[:200]


class ToolFailure(Exception):
    """A tool could not do what was asked; the message goes back to the model as the tool's error."""


@dataclass
class ToolCall:
    """What a handler receives: the shared services, who is calling, and the arguments."""

    services: Any  # constellation.tools.server.ToolServices
    context: RunContext
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    properties: dict[str, Any]
    required: list[str]
    read_only: bool
    handler: Callable[[ToolCall], Any]
    available: Callable[[RunContext], bool] = field(default=lambda context: True)

    @property
    def input_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.properties, "required": self.required}


STRING = {"type": "string"}
OBJECT = {"type": "object"}
NUMBER = {"type": "number"}


def in_chat(context: RunContext) -> bool:
    return context.chat_id is not None


def talking(context: RunContext) -> bool:
    """A person is in the chat now, as opposed to a scheduled run that only reports back to it."""
    return in_chat(context) and context.loop_id is None


def may_write_model_facts(context: RunContext) -> bool:
    return context.may_write_model_facts


def has_repo(context: RunContext) -> bool:
    return context.repo_root is not None


def all_tools() -> list[ToolDef]:
    """Every tool, in the order models see them. Imported lazily so the modules can import this one."""
    from constellation.tools import connection_tools, graph_tools, loop_tools, proposal_tools, scan_tools

    return [*graph_tools.TOOLS, *scan_tools.TOOLS, *proposal_tools.TOOLS, *connection_tools.TOOLS,
            *loop_tools.TOOLS]


def tools_for(context: RunContext) -> list[ToolDef]:
    return [t for t in all_tools() if t.available(context)]
