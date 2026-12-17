"""ChatRunner: one chat turn = one model run. See tasks/CHAT.md.

A chat is a job with kind="chat" that rests in `idle` between turns. `begin_turn` claims the chat
(idle -> running, so a second message gets TurnInProgress) and stores the `user_message` event;
`run_turn` runs the model with the last 30 dialogue events as history, stores the reply as a `message`
event and puts the chat back to `idle`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from constellation.agents.models import AgentDef
from constellation.agents.runner import run_agent
from constellation.agents.store import AgentStore
from constellation.connectors.scrub import scrub, scrub_obj
from constellation.harness.base import ToolRegistryRuntime, RunTask
from constellation.harness.model_access import ModelAccess, model_access
from constellation.harness.onboarding.ask import SessionContext
from constellation.harness.onboarding.jobs import JobStore
from constellation.questions.service import QuestionService
from constellation.sessions.models import EventType
from constellation.sessions.recorder import GraphRecorder

AGENT_KEY = "chat"
HISTORY_EVENTS = 30

CHAT_AGENT = AgentDef(
    id=f"agent:{AGENT_KEY}",
    name="Chat",
    description="Talks with the person about the architecture graph, reads and scans, proposes changes as cards.",
    system_prompt=(
        "You are the assistant of Constellation, an architecture graph of applications, services, owners and "
        "data sources. Talk with the person in short, plain sentences. Use your tools to look things up and to "
        "run scans; say briefly what you did. Never change the graph directly: propose a change and let the "
        "person accept it on the card. Ask one specific question at a time when a fact is missing. Never read "
        "a private source without a grant. Never delete anything. The conversation so far is in `history`; "
        "answer the new message."
    ),
    max_turns=30,
    max_budget_usd=3.0,
)


class TurnInProgress(Exception):
    pass


@dataclass
class Turn:
    n: int
    seq: int  # seq of this turn's user_message event
    text: str


def chat_tool_registry(graph: Any, session: Any = None, **kw: Any):
    """The chat tools (T121); until that module exists the onboarding tools are used."""
    try:
        from constellation.harness.chat.tools import chat_registry
    except ImportError:
        from constellation.harness.onboarding.tools import onboarding_registry as chat_registry
    return chat_registry(graph, session=session, **kw)


def history_item(ev: Any) -> dict[str, str] | None:
    t, p = ev.type, ev.payload
    if t == EventType.USER_MESSAGE:
        return {"role": "user", "text": p["text"]}
    if t == EventType.MESSAGE:
        return {"role": "agent", "text": p["text"]}
    if t == EventType.ANSWER:
        value = f" {p['value']}" if p.get("value") is not None else ""
        return {"role": "answer", "text": f"answer to {p['question_id']}: {p['action']}{value}"}
    if t == EventType.TOOL:
        return {"role": "tool", "text": f"{p['name']}: {p['summary']}"}
    return None


class ChatRunner:
    """`runtime_factory(session) -> ToolRegistryRuntime` builds the per-turn runtime so its registry has ask_user."""

    def __init__(self, *, graph: Any, agents: AgentStore, jobs: JobStore, runtime: ToolRegistryRuntime | None = None,
                 events: Any = None, broker: Any = None, recorder: Any = None, questions: Any = None,
                 runtime_factory: Callable[[SessionContext], ToolRegistryRuntime] | None = None,
                 access: Callable[[], ModelAccess] = model_access, poll_interval: float = 2.0) -> None:
        self.graph, self.agents, self.jobs, self.runtime = graph, agents, jobs, runtime
        self.events = events if events is not None else getattr(jobs, "events", None)
        self.broker, self.questions = broker, questions
        self.recorder = recorder if recorder is not None else (
            GraphRecorder(graph.store.database_url, self.events) if self.events is not None else None)
        self.runtime_factory, self.access, self.poll_interval = runtime_factory, access, poll_interval

    # ------------------------------------------------------------------ claim
    def begin_turn(self, job_id: str, text: str) -> Turn:
        """idle (or interrupted) -> running, then store the user message. Raises TurnInProgress."""
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        try:
            if job.status == "interrupted":
                self.jobs.set_status(job_id, "idle")
            self.jobs.set_status(job_id, "running")
        except ValueError:  # running, waiting_for_user, or lost the race
            raise TurnInProgress(job_id) from None
        n = sum(1 for e in self.events.list_after(job_id, 0)
                if e.type == EventType.TURN and e.payload["state"] == "start") + 1
        ev = self.events.append(job_id, EventType.USER_MESSAGE, {"text": text})
        return Turn(n=n, seq=ev.seq, text=ev.payload["text"])

    # ------------------------------------------------------------------ the turn
    def _emit(self, job_id: str, type_: EventType, payload: dict[str, Any]) -> None:
        self.events.append(job_id, type_, payload)

    def _record(self, job_id: str) -> None:
        if self.recorder is not None:
            self.recorder.poll(job_id)

    async def _poll_loop(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(self.poll_interval)
            try:
                await asyncio.to_thread(self._record, job_id)
            except Exception:
                pass

    def _history(self, job_id: str, turn: Turn) -> list[dict[str, str]]:
        items = []
        for e in self.events.list_after(job_id, 0):
            if e.seq < turn.seq and (item := history_item(e)):
                items.append(scrub_obj(item))
        return items[-(HISTORY_EVENTS - 1):]  # the new message is the 30th

    def _session(self, job_id: str) -> SessionContext:
        questions = self.questions or QuestionService(self.graph)
        return SessionContext(broker=self.broker, events=self.events, jobs=self.jobs, questions=questions,
                              job_id=job_id)

    async def run_turn(self, job_id: str, turn: Turn) -> None:
        poller = None
        self._emit(job_id, EventType.TURN, {"state": "start", "n": turn.n})
        try:
            access = self.access()
            if not access.ok:
                self._emit(job_id, EventType.MESSAGE, {"role": "agent", "text": scrub(access.message),
                                                    "code": "no_model_access"})
                return
            job = self.jobs.get(job_id)
            if self.recorder is not None and hasattr(self.recorder, "mark"):
                self.recorder.mark(job_id)
                poller = asyncio.create_task(self._poll_loop(job_id))
            self.agents.insert_def_if_absent(CHAT_AGENT)
            context = {"history": await asyncio.to_thread(self._history, job_id, turn),
                       "application_id": job.subject_id, "title": job.params.get("title")}
            runtime = self.runtime
            if self.runtime_factory is not None:
                runtime = self.runtime_factory(self._session(job_id))
            run = await run_agent(self.agents, runtime, AGENT_KEY,
                                  RunTask(instruction=scrub(turn.text), context=context), trigger="chat")
            await asyncio.to_thread(self._record, job_id)
            out = run.outcome.get("output") if isinstance(run.outcome, dict) else None
            if (out or "").strip():
                self._emit(job_id, EventType.MESSAGE, {"role": "agent", "text": scrub(out.strip())[:4000]})
            if run.status != "succeeded":
                reason = scrub(run.reason or run.status)[:300]
                self._emit(job_id, EventType.ERROR, {"code": "turn_failed", "message": reason})
        except Exception as exc:
            self._emit(job_id, EventType.ERROR, {"code": "turn_failed",
                                                 "message": scrub(f"{type(exc).__name__}: {exc}")[:300]})
        finally:
            if poller is not None:
                poller.cancel()
                await asyncio.gather(poller, return_exceptions=True)
            self._finish(job_id, turn)

    def _finish(self, job_id: str, turn: Turn) -> None:
        """Close the turn and put the chat back to idle, whatever happened."""
        try:
            self._emit(job_id, EventType.TURN, {"state": "end", "n": turn.n})
            job = self.jobs.get(job_id)
            if job is not None and job.status == "waiting_for_user":
                self.jobs.set_status(job_id, "interrupted")
            if job is not None and job.status in ("running", "waiting_for_user", "interrupted"):
                self.jobs.set_status(job_id, "idle")
        except Exception:
            import logging

            logging.getLogger(__name__).exception("could not close chat turn %s", job_id)
