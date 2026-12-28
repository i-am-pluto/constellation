"""Turns Claude's stream-json messages into RunEvents.

The `claude` CLI prints one JSON object per line (`--output-format stream-json --include-partial-messages`), and
claude-agent-sdk yields the same messages as Python objects. Both runtimes convert what they receive into these
plain dicts and pass them through `StreamMapper`, so the two modes report exactly the same events.
"""

from __future__ import annotations

import json
from typing import Any

from constellation.shared.redaction import scrub
from constellation.harness.runtime.models import RunEvent, RunResult

MAX_TOOL_RESULT_CHARS = 4000
# Result subtypes that mean a cap stopped the run rather than an error.
CAPPED_SUBTYPES = {"error_max_turns", "error_max_budget_usd"}


def _tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = "".join(str(c.get("text", "")) if isinstance(c, dict) else str(c) for c in content)
    else:
        text = json.dumps(content, default=str)
    return text if len(text) <= MAX_TOOL_RESULT_CHARS else text[:MAX_TOOL_RESULT_CHARS] + "...[truncated]"


def _delta_events(message: dict[str, Any]) -> list[RunEvent]:
    event = message.get("event") or {}
    delta = event.get("delta") or {}
    if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
        return [RunEvent(kind="text_delta", data={"text": delta.get("text", "")})]
    return []


def _tool_result_events(message: dict[str, Any]) -> list[RunEvent]:
    content = (message.get("message") or {}).get("content")
    return [RunEvent(kind="tool_result", data={"tool_use_id": b.get("tool_use_id"),
                                               "is_error": bool(b.get("is_error")),
                                               "text": scrub(_tool_result_text(b.get("content")))})
            for b in content or [] if isinstance(b, dict) and b.get("type") == "tool_result"]


class StreamMapper:
    """Feed it each stream message with `events(message)`; read the outcome with `result()` at the end."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.text_blocks: list[str] = []
        self.final: dict[str, Any] | None = None

    def events(self, message: dict[str, Any]) -> list[RunEvent]:
        kind = message.get("type")
        if message.get("session_id"):
            self.session_id = message["session_id"]
        if kind == "stream_event":
            return _delta_events(message)
        if kind == "assistant":
            return self._assistant_events(message)
        if kind == "user":
            return _tool_result_events(message)
        if kind == "result":
            return self._final_events(message)
        return []

    def _assistant_events(self, message: dict[str, Any]) -> list[RunEvent]:
        out = []
        for block in (message.get("message") or {}).get("content") or []:
            if block.get("type") == "text" and block.get("text"):
                self.text_blocks.append(block["text"])
                out.append(RunEvent(kind="text", data={"text": block["text"]}))
            elif block.get("type") == "tool_use":
                out.append(RunEvent(kind="tool_use", data={"id": block.get("id"), "name": block.get("name"),
                                                           "input": block.get("input") or {}}))
        return out

    def _final_events(self, message: dict[str, Any]) -> list[RunEvent]:
        self.final = message
        return [RunEvent(kind="result", data={
            "subtype": message.get("subtype"), "is_error": bool(message.get("is_error")),
            "turns": message.get("num_turns", 0), "cost_usd": message.get("total_cost_usd"),
            "text": message.get("result") or "", "session_id": self.session_id})]

    def result(self) -> RunResult:
        final = self.final
        if final is None:
            return RunResult(ok=False, error="the run ended without a result", error_code="harness_failed",
                             session_id=self.session_id)
        subtype = final.get("subtype")
        output = final.get("result") or "\n".join(self.text_blocks)
        common = dict(output=output, turns=final.get("num_turns", 0), cost_usd=final.get("total_cost_usd"),
                      session_id=self.session_id, data={"subtype": subtype})
        if subtype in CAPPED_SUBTYPES:
            return RunResult(ok=False, error=f"capped: {subtype}", error_code="capped", **common)
        if final.get("is_error"):
            reason = "; ".join(final.get("errors") or []) or str(subtype)
            return RunResult(ok=False, error=scrub(reason), error_code="model_error", **common)
        return RunResult(ok=True, **common)
