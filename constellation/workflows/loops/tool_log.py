"""What an unattended run actually read: every vendor tool call and whether it worked."""

from __future__ import annotations

from constellation.agent.harness.models import RunEvent
from constellation.workflows.tools.catalog import CONSTELLATION_SERVER, call_summary, short_tool_name


class ToolLog:
    def __init__(self) -> None:
        self.reads: list[str] = []
        self.outcomes: list[bool] = []
        self._calls: dict[str, str] = {}

    async def on_event(self, event: RunEvent) -> None:
        data = event.data
        server = str(data.get("server", ""))
        if event.kind == "tool_use" and server not in ("", CONSTELLATION_SERVER):
            name = short_tool_name(server, str(data.get("tool", "")))
            self._calls[str(data.get("id"))] = f"{name} {call_summary(data.get('input'))}".strip()
        elif event.kind == "tool_result" and str(data.get("tool_use_id")) in self._calls:
            failed = bool(data.get("is_error"))
            self.outcomes.append(not failed)
            self.reads.append(f"- {self._calls[str(data.get('tool_use_id'))]}: {'failed' if failed else 'ok'}")
