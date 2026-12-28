"""Turns the harness's events into chat events while a turn's run goes on."""

from __future__ import annotations

import json
from typing import Any

from constellation.workflows.chat.proposals import ProposalService
from constellation.agent.harness.models import RunEvent
from constellation.shared.redaction import scrub, scrub_obj
from constellation.workflows.sessions.models import EventType
from constellation.workflows.tools.catalog import call_summary, short_tool_name


class TurnStream:
    def __init__(self, events: Any, proposals: ProposalService, chat_id: str) -> None:
        self.events, self.proposals, self.chat_id = events, proposals, chat_id
        self.tool_names: dict[str, str] = {}
        self.shown_proposals = {p.id for p in proposals.list_for_chat(chat_id)}
        self.focus: str | None = None
        self.produced_anything = False

    async def on_event(self, event: RunEvent) -> None:
        data = event.data
        if event.kind == "text_delta" and data.get("text"):
            self.produced_anything = True
            self.events.append(self.chat_id, EventType.MESSAGE_DELTA, {"text": scrub(data["text"])})
        elif event.kind == "tool_use":
            self._show_tool_call(data)
        elif event.kind == "tool_result":
            self._after_tool_result(data)

    def _show_tool_call(self, data: dict[str, Any]) -> None:
        self.produced_anything = True
        name = short_tool_name(str(data.get("server", "")), str(data.get("tool", "")))
        self.tool_names[str(data.get("id"))] = name
        self.events.append(self.chat_id, EventType.TOOL, {"name": name, "summary": call_summary(data.get("input"))})

    def _after_tool_result(self, data: dict[str, Any]) -> None:
        name = self.tool_names.get(str(data.get("tool_use_id")), "")
        if name == "show_in_graph" and not data.get("is_error"):
            self.focus = _first_shown(data.get("text")) or self.focus
        self.emit_new_proposals()

    def emit_new_proposals(self) -> None:
        for proposal in self.proposals.list_for_chat(self.chat_id):
            if proposal.id not in self.shown_proposals:
                self.shown_proposals.add(proposal.id)
                self.events.append(self.chat_id, EventType.PROPOSAL, {
                    "id": proposal.id, "kind": proposal.kind, "payload": scrub_obj(proposal.payload),
                    "reason": scrub(proposal.reason)})


def _first_shown(text: Any) -> str | None:
    try:
        shown = json.loads(text).get("show") or []
    except (TypeError, ValueError, AttributeError):
        return None
    return shown[0] if shown else None
