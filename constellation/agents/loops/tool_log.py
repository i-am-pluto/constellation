"""What an unattended run actually read: every vendor tool call and whether it worked."""

from __future__ import annotations

from constellation.harness.runtime.models import RunEvent
from constellation.agents.tools.catalog import CONSTELLATION_SERVER_PREFIX, call_summary, short_tool_name


class ToolLog:
    def __init__(self) -> None:
        self.reads: list[str] = []
        self.outcomes: list[bool] = []
        self._calls: dict[str, str] = {}

    async def on_event(self, event: RunEvent) -> None:
        data = event.data
        name = str(data.get("name", ""))
        if event.kind == "tool_use" and name.startswith("mcp__") and not name.startswith(CONSTELLATION_SERVER_PREFIX):
            self._calls[str(data.get("id"))] = f"{short_tool_name(name)} {call_summary(data.get('input'))}".strip()
        elif event.kind == "tool_result" and str(data.get("tool_use_id")) in self._calls:
            failed = bool(data.get("is_error"))
            self.outcomes.append(not failed)
            self.reads.append(f"- {self._calls[str(data.get('tool_use_id'))]}: {'failed' if failed else 'ok'}")
