"""Chat API: a chat is a job with kind "chat"; a turn streams, and proposals wait for a person's decision."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from constellation.agents.store import AgentStore
from constellation.api.routers import sessions
from constellation.api.routers.agents import get_agent_store, get_harness_runtime
from constellation.api.routers.onboarding import (get_base_url, get_event_log, get_graph_service,
                                                    get_question_service, get_run_tokens, get_session_jobs,
                                                    get_tool_services)
from constellation.chat.proposals import ProposalClosed, ProposalNotFound
from constellation.chat.runner import UNTITLED, ChatRunner, TurnInProgress, title_from
from constellation.graph.models import EdgeType, NodeType
from constellation.graph.service import GraphService
from constellation.onboarding.jobs import JobStore
from constellation.questions.service import QuestionService
from constellation.redaction import scrub
from constellation.tools.run_tokens import RunTokens
from constellation.tools.server import ToolServices

router = APIRouter(tags=["chat"])
MAX_TEXT = 8000


def _fail(status: int, code: str, message: str) -> JSONResponse:
    """Standard envelope `{error:{code,message}}`; `detail` carries the same pair like the sessions routes."""
    body = {"code": code, "message": message}
    return JSONResponse({"error": body, "detail": body}, status_code=status)


def get_chat_runner(graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                    agents: AgentStore = Depends(get_agent_store),
                    runtime: Any = Depends(get_harness_runtime), events: Any = Depends(get_event_log),
                    services: ToolServices = Depends(get_tool_services),
                    tokens: RunTokens = Depends(get_run_tokens)) -> ChatRunner:
    return ChatRunner(graph=graph, jobs=jobs, events=events, runtime=runtime, services=services, tokens=tokens,
                      base_url=get_base_url(), agents=agents)


def _chat(jobs: JobStore, chat_id: str):
    job = jobs.get(chat_id)
    return job if job is not None and job.kind == "chat" else None


def _view(jobs: JobStore, events: Any, questions: QuestionService, chat_id: str) -> dict[str, Any]:
    view = sessions.session_view(jobs, events, questions, chat_id)
    view["title"] = _title(events, chat_id, view["params"].get("title", ""))
    view["application_id"] = view["subject_id"]
    view["open_questions"] = view["questions"]
    return view


def _title(events: Any, chat_id: str, stored: str) -> str:
    """Chats from before titles were set are named by their first message."""
    if stored != UNTITLED:
        return stored
    first = next((e for e in events.list_after(chat_id, 0, limit=10) if e.type.value == "user_message"), None)
    return title_from(first.payload["text"]) if first else UNTITLED


class ChatCreate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    application_id: str | None = None


class MessageBody(BaseModel):
    text: str = Field(max_length=MAX_TEXT)


class ProposalDecision(BaseModel):
    action: Literal["accept", "reject", "edit"]
    value: Any = None
    by: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")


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
    return [{"id": j.id, "title": _title(events, j.id, j.params.get("title", "")), "application_id": j.subject_id, "status": j.status,
             "updated_at": j.updated_at.isoformat() if j.updated_at else None,
             "last_message": _preview(events, j.id)}
            for j in jobs.list(limit=max(1, min(limit, 200)), kind="chat")]


@router.get("/api/chat/suggestions")
def suggestions(graph: GraphService = Depends(get_graph_service)) -> list[dict[str, str]]:
    """Up to four things worth asking, taken from what the graph has and lacks."""
    apps = sorted((n for n in graph.list_nodes(type=NodeType.APPLICATION, limit=200) if not n.tombstoned),
                  key=lambda n: n.name)
    scan = {"label": "Scan a repo", "text": "Scan /repos/"}
    if not apps:
        return [scan, {"label": "What can you do?", "text": "What can you do?"}]
    out = []
    owned = {e.src for e in graph.list_edges(type=EdgeType.OWNED_BY, limit=1000) if not e.tombstoned}
    nobody = next((a for a in apps if a.id not in owned), None)
    if nobody:
        out.append({"label": f"Who owns {nobody.name}?", "text": f"Who owns {nobody.name}?"})
    out.append({"label": "Watch logs for errors",
                "text": "Watch my apps' logs for errors every morning and give me a report."})
    out.append({"label": "What is missing?", "text": "Which apps are missing information, and what should we fix first?"})
    out.append(scan)
    return out[:4]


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
    _turns(request.app)[chat_id] = sessions._spawn(request.app, chat_id, jobs,
                                                  lambda jid: runner.run_turn(jid, turn))
    return {"turn": turn.n}


def _turns(app: Any) -> dict[str, asyncio.Task]:
    """The running turn of each chat, so Stop can cancel it."""
    if getattr(app.state, "chat_turns", None) is None:
        app.state.chat_turns = {}
    return app.state.chat_turns


@router.post("/api/chat/{chat_id}/stop")
async def stop_turn(chat_id: str, body: dict[str, Any], request: Request,
                    jobs: JobStore = Depends(get_session_jobs)):
    """Stop the reply being written. The required JSON body keeps other sites' forms from calling this."""
    if _chat(jobs, chat_id) is None:
        return _fail(404, "chat_not_found", "chat not found")
    task = _turns(request.app).pop(chat_id, None)
    if task is None or task.done():
        return {"stopped": False}
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    if jobs.get(chat_id).status == "running":  # cancelled before it began
        jobs.set_status(chat_id, "idle")
    return {"stopped": True}


@router.post("/api/chat/{chat_id}/proposals/{proposal_id}")
async def decide_proposal(chat_id: str, proposal_id: str, body: ProposalDecision,
                          jobs: JobStore = Depends(get_session_jobs), runner: ChatRunner = Depends(get_chat_runner),
                          services: ToolServices = Depends(get_tool_services)):
    """Accept, reject or edit a proposal card. Applying happens once; a second decision gets 409."""
    if _chat(jobs, chat_id) is None:
        return _fail(404, "chat_not_found", "chat not found")
    try:
        proposal = services.proposals.get(proposal_id)
    except ProposalNotFound:
        return _fail(404, "proposal_not_found", "proposal not found")
    if proposal.chat_id != chat_id:
        return _fail(404, "proposal_not_found", "proposal not found")
    try:
        decided = await runner.decide(chat_id, proposal_id, body.action, body.value, by=body.by)
    except ProposalClosed:
        return _fail(409, "proposal_closed", "this proposal was already decided")
    except ProposalNotFound:
        return _fail(404, "proposal_not_found", "proposal not found")
    return decided.model_dump(mode="json")


# events (SSE, never ends for a chat) and answers are the sessions handlers
router.add_api_route("/api/chat/{session_id}/events", sessions.session_events, methods=["GET"])
router.add_api_route("/api/chat/{session_id}/answer", sessions.answer_session, methods=["POST"])
