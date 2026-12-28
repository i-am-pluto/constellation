"""The tool catalog: every tool Constellation offers an agent, and which runs may see it.

A tool is a `ToolDef`: a name, a description the model reads, a JSON schema for its arguments, whether it only
reads, and a handler. Which tools a run sees depends on its RunContext (for example only onboarding runs may
record facts, and only chat turns may propose changes). Handlers raise `ToolFailure` with a sentence the model
can act on; everything they return is redacted before it leaves the server.
"""

from __future__ import annotations

import json
from typing import Any

from constellation.shared.redaction import scrub
from constellation.workflows.tools.models import RunContext, ToolDef


CONSTELLATION_SERVER = "constellation"  # the MCP server name of these tools in a run


def short_tool_name(server: str, tool: str) -> str:
    """Constellation's own tools by name alone; vendor tools keep their server: notion/search."""
    return tool if server in ("", CONSTELLATION_SERVER) else f"{server}/{tool}"


def call_summary(tool_input: Any) -> str:
    """One short line of what a tool was asked, never its output."""
    if not isinstance(tool_input, dict) or not tool_input:
        return ""
    parts = [f"{k}={json.dumps(v)[:60]}" for k, v in list(tool_input.items())[:3]]
    return scrub(", ".join(parts))[:200]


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
    from constellation.workflows.tools import connection_tools, graph_tools, loop_tools, proposal_tools, scan_tools

    return [*graph_tools.TOOLS, *scan_tools.TOOLS, *proposal_tools.TOOLS, *connection_tools.TOOLS,
            *loop_tools.TOOLS]


def tools_for(context: RunContext) -> list[ToolDef]:
    return [t for t in all_tools() if t.available(context)]
