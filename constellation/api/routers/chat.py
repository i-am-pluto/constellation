"""Chat API (tasks/CHAT.md): a chat is a job with kind="chat"; events, SSE and answers are the sessions routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from constellation.agents.store import AgentStore
from constellation.api.routers import sessions
from constellation.api.routers.agents import get_agent_store, get_harness_runtime
from constellation.api.routers.onboarding import (get_broker, get_event_log, get_graph_service, get_question_service,
                                                  get_session_jobs)
from constellation.connectors.scrub import scrub
from constellation.graph.service import GraphService
from constellation.harness.base import ToolRegistryRuntime
from constellation.harness.chat.runner import ChatRunner, TurnInProgress
from constellation.harness.onboarding.jobs import JobStore
from constellation.questions.service import QuestionService
from constellation.sessions.broker import SessionBroker

router = APIRouter(tags=["chat"])
MAX_TEXT = 8000


def _fail(status: int, code: str, message: str) -> JSONResponse:
    """Standard envelope `{error:{code,message}}`; `detail` carries the same pair like the sessions routes."""
    body = {"code": code, "message": message}
    return JSONResponse({"error": body, "detail": body}, status_code=status)


def get_chat_runtime_factory() -> Any:
    """Overridden by the app (`api.app.get_chat_runtime_factory`); None keeps the shared runtime (no ask_user)."""
    return None


def get_chat_runner(graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                    agents: AgentStore = Depends(get_agent_store),
                    runtime: ToolRegistryRuntime = Depends(get_harness_runtime), events: Any = Depends(get_event_log),
                    broker: SessionBroker = Depends(get_broker),
                    questions: QuestionService = Depends(get_question_service),
                    runtime_factory: Any = Depends(get_chat_runtime_factory)) -> ChatRunner:
    return ChatRunner(graph=graph, agents=agents, jobs=jobs, runtime=runtime, events=events, broker=broker,
                      questions=questions, runtime_factory=runtime_factory)


def _chat(jobs: JobStore, chat_id: str):
    job = jobs.get(chat_id)
    return job if job is not None and job.kind == "chat" else None


def _view(jobs: JobStore, events: Any, questions: QuestionService, chat_id: str) -> dict[str, Any]:
    view = sessions.session_view(jobs, events, questions, chat_id)
    view["title"] = view["params"].get("title", "")
    view["application_id"] = view["subject_id"]
    view["open_questions"] = view["questions"]
    return view


class ChatCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    application_id: str | None = None


class MessageBody(BaseModel):
    text: str = Field(max_length=MAX_TEXT)


@router.post("/api/chat", status_code=201)
def create_chat(body: ChatCreate, graph: GraphService = Depends(get_graph_service),
                jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
                questions: QuestionService = Depends(get_question_service)):
    if body.application_id and graph.get_node(body.application_id) is None:
        return _fail(404, "application_not_found", "application not found")
    title = scrub((body.title or "").strip()) or "New chat"
    job = jobs.create(kind="chat", subject_id=body.application_id, params={"title": title}, layers=(),
                      status="idle")
    return _view(jobs, events, questions, job.id)


def _preview(events: Any, chat_id: str) -> str | None:
    last = events.last_seq(chat_id)
    for ev in reversed(events.list_after(chat_id, max(0, last - 40))):
        if ev.type.value in ("message", "user_message"):
            return ev.payload["text"][:140]
    return None


@router.get("/api/chat")
def list_chats(limit: int = 50, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log)):
    return [{"id": j.id, "title": j.params.get("title", ""), "application_id": j.subject_id, "status": j.status,
             "updated_at": j.updated_at.isoformat() if j.updated_at else None,
             "last_message": _preview(events, j.id)}
            for j in jobs.list(limit=max(1, min(limit, 200)), kind="chat")]


@router.get("/api/chat/{chat_id}")
def get_chat(chat_id: str, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
             questions: QuestionService = Depends(get_question_service)):
    if _chat(jobs, chat_id) is None:
        return _fail(404, "chat_not_found", "chat not found")
    return _view(jobs, events, questions, chat_id)


@router.post("/api/chat/{chat_id}/messages", status_code=202)
async def send_message(chat_id: str, body: MessageBody, request: Request,
                       jobs: JobStore = Depends(get_session_jobs), runner: ChatRunner = Depends(get_chat_runner)):
    if _chat(jobs, chat_id) is None:
        return _fail(404, "chat_not_found", "chat not found")
    text = body.text.strip()
    if not text:
        return _fail(422, "empty_message", "message is empty")
    try:
        turn = runner.begin_turn(chat_id, text)
    except TurnInProgress:
        return _fail(409, "turn_in_progress", "the agent is still working on the previous message")
    sessions._spawn(request.app, chat_id, jobs, lambda jid: runner.run_turn(jid, turn))
    return {"turn": turn.n}


# events (SSE, never ends for a chat) and answers are the sessions handlers
router.add_api_route("/api/chat/{session_id}/events", sessions.session_events, methods=["GET"])
router.add_api_route("/api/chat/{session_id}/answer", sessions.answer_session, methods=["POST"])
