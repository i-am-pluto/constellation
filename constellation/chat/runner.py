"""A chat turn is one harness run that continues the chat's own session.

A chat is a job with kind "chat" that rests in `idle` between turns. `begin_turn` claims it (idle -> running,
so a second message meanwhile gets TurnInProgress) and stores the person's message. `run_turn` runs the agent:
the first turn starts a harness session, every later turn resumes it, so the conversation lives in the session
and the prompt carries only the new message (plus the proposals decided since the last turn). While the run
streams, the turn appends `message_delta`, `tool` and `proposal` events; at the end a `message` (or an `error`),
and the chat goes back to `idle` whatever happened.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any

from constellation.agents.models import AgentDef
from constellation.agents.runner import run_agent
from constellation.agents.store import AgentStore
from constellation.chat import decisions
from constellation.chat.prompt import system_prompt, turn_prompt
from constellation.chat.proposals import Proposal
from constellation.harness.base import HarnessRuntime, RunEvent, RunRequest, RunResult
from constellation.harness.privacy import GraphGrantStore
from constellation.redaction import scrub, scrub_obj
from constellation.sessions.models import EventType
from constellation.tools.catalog import CONSTELLATION_SERVER_PREFIX
from constellation.tools.run_tokens import RunContext, RunTokens
from constellation.tools.server import ToolServices, run_access
from constellation.vendors.skill_stack import run_assembly

MODEL_ID = "claude"  # in the source of facts a model writes: model:claude:<how>
MAX_REPLY_CHARS = 8000
UNTITLED = "New chat"
MAX_TITLE = 60


def title_from(text: str) -> str:
    """A chat's name: the first line of its first message, cut at a word."""
    line = " ".join(text.strip().split("\n", 1)[0].split())
    if len(line) <= MAX_TITLE:
        return line or UNTITLED
    return line[:MAX_TITLE].rsplit(" ", 1)[0] + "…"

CHAT_AGENT = AgentDef(id="agent:chat", name="Chat", description="Answers questions about the graph and the tools "
                      "connected to it; proposes changes for a person to accept.", system_prompt="",
                      max_turns=30, max_budget_usd=3.0)


# What the claude CLI reports when --resume names a session it no longer has.
SESSION_NOT_FOUND = "No conversation found"

class TurnInProgress(Exception):
    pass


@dataclass
class Turn:
    n: int
    text: str


class ChatRunner:
    def __init__(self, *, graph: Any, jobs: Any, events: Any, runtime: HarnessRuntime, services: ToolServices,
                 tokens: RunTokens, base_url: str, agents: AgentStore) -> None:
        self.graph, self.jobs, self.events, self.runtime = graph, jobs, events, runtime
        self.services, self.tokens, self.base_url, self.agents = services, tokens, base_url, agents

    # ------------------------------------------------------------------ claim
    def begin_turn(self, chat_id: str, text: str) -> Turn:
        """idle (or interrupted, from an older version) -> running, then store the message."""
        job = self.jobs.get(chat_id)
        if job is None:
            raise KeyError(chat_id)
        try:
            if job.status == "interrupted":
                self.jobs.set_status(chat_id, "idle")
            self.jobs.set_status(chat_id, "running")
        except ValueError:  # already running, or another request won the race
            raise TurnInProgress(chat_id) from None
        n = sum(1 for e in self.events.list_after(chat_id, 0)
                if e.type == EventType.TURN and e.payload["state"] == "start") + 1
        stored = self.events.append(chat_id, EventType.USER_MESSAGE, {"text": text})
        if job.params.get("title", UNTITLED) == UNTITLED:
            self.jobs.update_params(chat_id, title=title_from(stored.payload["text"]))
        return Turn(n=n, text=stored.payload["text"])

    # ------------------------------------------------------------------ the turn
    async def run_turn(self, chat_id: str, turn: Turn) -> None:
        decided = self._decided_since_last_turn(chat_id)
        self._emit(chat_id, EventType.TURN, {"state": "start", "n": turn.n})
        try:
            readiness = self.runtime.readiness()
            if not readiness.ok:
                self._emit(chat_id, EventType.MESSAGE, {"role": "agent", "text": scrub(readiness.message),
                                                        "code": "harness_not_ready"})
                return
            await self._run(chat_id, turn, decided)
        except asyncio.CancelledError:  # the person pressed Stop: keep what was already written
            written = "".join(e.payload["text"] for e in self._this_turn(chat_id)
                              if e.type == EventType.MESSAGE_DELTA)
            self._emit(chat_id, EventType.MESSAGE, {"role": "agent", "code": "stopped",
                                                    "text": written[:MAX_REPLY_CHARS] or "Stopped."})
            raise
        except Exception as exc:
            self._emit(chat_id, EventType.ERROR, {"code": "turn_failed",
                                                  "message": scrub(f"{type(exc).__name__}: {exc}")[:300]})
        finally:
            self._finish(chat_id, turn)

    async def _run(self, chat_id: str, turn: Turn, decided: list[dict[str, Any]]) -> None:
        job = self.jobs.get(chat_id)
        application = self.graph.get_node(job.subject_id) if job.subject_id else None
        context = RunContext(run_id=uuid.uuid4().hex, chat_id=chat_id, application_id=job.subject_id,
                             model_id=MODEL_ID)
        self.agents.insert_def_if_absent(CHAT_AGENT)
        stream = _TurnStream(self, chat_id)
        session_id = job.params.get("harness_session_id")
        with run_access(self.tokens, self.base_url, context) as constellation_server:
            assembly = await run_assembly(self.graph, self.services.vendors, context, constellation_server,
                                          granted=GraphGrantStore(self.graph).is_granted)
            request = RunRequest(
                system_prompt=system_prompt(application, assembly.prompt_skill_index),
                prompt=turn_prompt(scrub(turn.text), decided), session_id=session_id, resume=bool(session_id),
                mcp_servers=assembly.mcp_servers, plugin_dirs=assembly.plugin_dirs,
                allowed_tools=assembly.allowed_tools, disallowed_tools=assembly.disallowed_tools)
            result = await self._run_agent(request, stream)
            if (not result.ok and request.resume and not stream.produced_anything
                    and SESSION_NOT_FOUND in (result.error or "")):
                # the session is gone (for example the harness's own files were cleared): start a new one
                request = request.model_copy(update={"session_id": None, "resume": False})
                result = await self._run_agent(request, stream)
        stream.emit_new_proposals()
        if result.session_id and (result.ok or not session_id):  # a failed run never replaces a live session
            self.jobs.update_params(chat_id, harness_session_id=result.session_id)
        reply = scrub((result.output or "").strip())[:MAX_REPLY_CHARS]
        if reply:
            message: dict[str, Any] = {"role": "agent", "text": reply}
            if stream.focus:
                message["focus"] = stream.focus
            self._emit(chat_id, EventType.MESSAGE, message)
        if not result.ok:
            self._emit(chat_id, EventType.ERROR, {"code": result.error_code or "turn_failed",
                                                  "message": scrub(result.error or "the run failed")[:300]})

    async def _run_agent(self, request: RunRequest, stream: "_TurnStream") -> RunResult:
        _, result = await run_agent(self.agents, self.runtime, "chat", request, trigger="chat",
                                    on_event=stream.on_event)
        return result

    # ------------------------------------------------------------------ decisions
    async def decide(self, chat_id: str, proposal_id: str, action: str, value: Any, *, by: str) -> Proposal:
        """Apply a person's decision on a proposal card and append `proposal_decided` to the chat.
        Raises ProposalClosed when it was already decided."""
        proposal = await decisions.decide(self.services, proposal_id, action, value, by=by)
        self._emit(chat_id, EventType.PROPOSAL_DECIDED, {"id": proposal.id, "status": proposal.status,
                                                         "outcome": scrub_obj(proposal.outcome)})
        return proposal

    def _decided_since_last_turn(self, chat_id: str) -> list[dict[str, Any]]:
        """`proposal_decided` events after the previous turn started: that turn's prompt could not include them."""
        decided: list[dict[str, Any]] = []
        for event in self.events.list_after(chat_id, 0):
            if event.type == EventType.TURN and event.payload["state"] == "start":
                decided = []
            elif event.type == EventType.PROPOSAL_DECIDED:
                decided.append(event.payload)
        return decided

    # ------------------------------------------------------------------ bookkeeping
    def _emit(self, chat_id: str, type_: EventType, payload: dict[str, Any]) -> None:
        self.events.append(chat_id, type_, payload)

    def _this_turn(self, chat_id: str) -> list[Any]:
        events = self.events.list_after(chat_id, 0)
        start = max((i for i, e in enumerate(events)
                     if e.type == EventType.TURN and e.payload["state"] == "start"), default=0)
        return events[start:]

    def _finish(self, chat_id: str, turn: Turn) -> None:
        try:
            self._emit(chat_id, EventType.TURN, {"state": "end", "n": turn.n})
            job = self.jobs.get(chat_id)
            if job is not None and job.status in ("running", "interrupted"):
                self.jobs.set_status(chat_id, "idle")
        except Exception:
            import logging

            logging.getLogger(__name__).exception("could not close chat turn %s", chat_id)


class _TurnStream:
    """Turns the harness's events into chat events while the run goes on."""

    def __init__(self, runner: ChatRunner, chat_id: str) -> None:
        self.runner, self.chat_id = runner, chat_id
        self.tool_names: dict[str, str] = {}
        self.shown_proposals = {p.id for p in runner.services.proposals.list_for_chat(chat_id)}
        self.focus: str | None = None
        self.produced_anything = False

    async def on_event(self, event: RunEvent) -> None:
        data = event.data
        if event.kind == "text_delta" and data.get("text"):
            self.produced_anything = True
            self.runner._emit(self.chat_id, EventType.MESSAGE_DELTA, {"text": scrub(data["text"])})
        elif event.kind == "tool_use":
            self.produced_anything = True
            name = _short_tool_name(str(data.get("name", "")))
            self.tool_names[str(data.get("id"))] = name
            self.runner._emit(self.chat_id, EventType.TOOL, {"name": name, "summary": _summary(data.get("input"))})
        elif event.kind == "tool_result":
            name = self.tool_names.get(str(data.get("tool_use_id")), "")
            if name == "show_in_graph" and not data.get("is_error"):
                self.focus = _first_shown(data.get("text")) or self.focus
            self.emit_new_proposals()

    def emit_new_proposals(self) -> None:
        for proposal in self.runner.services.proposals.list_for_chat(self.chat_id):
            if proposal.id not in self.shown_proposals:
                self.shown_proposals.add(proposal.id)
                self.runner._emit(self.chat_id, EventType.PROPOSAL, {
                    "id": proposal.id, "kind": proposal.kind, "payload": scrub_obj(proposal.payload),
                    "reason": scrub(proposal.reason)})


def _short_tool_name(name: str) -> str:
    """mcp__constellation__search_graph -> search_graph; vendor tools keep their server: notion/search."""
    if name.startswith(CONSTELLATION_SERVER_PREFIX):
        return name.removeprefix(CONSTELLATION_SERVER_PREFIX)
    if name.startswith("mcp__"):
        server, _, tool = name.removeprefix("mcp__").partition("__")
        return f"{server}/{tool}"
    return name


def _summary(tool_input: Any) -> str:
    """One short line of what a tool was asked, never its output."""
    if not isinstance(tool_input, dict) or not tool_input:
        return ""
    parts = [f"{k}={json.dumps(v)[:60]}" for k, v in list(tool_input.items())[:3]]
    return scrub(", ".join(parts))[:200]


def _first_shown(text: Any) -> str | None:
    try:
        shown = json.loads(text).get("show") or []
    except (TypeError, ValueError, AttributeError):
        return None
    return shown[0] if shown else None
