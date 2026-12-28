"""Chat API: a chat is a job with kind "chat"; a turn streams, and proposals wait for a person's decision."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from constellation.workflows.chat.chat_view import chat_preview, chat_title, chat_view
from constellation.workflows.chat.dependencies import get_chat_runner, get_tool_services
from constellation.workflows.chat.exceptions import ProposalClosed, ProposalNotFound, TurnInProgress
from constellation.workflows.chat.runner import ChatRunner
from constellation.workflows.chat.schemas import ChatCreate, MessageBody, ProposalDecision
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.models import EdgeType, Node, NodeType
from constellation.graph.model.service import GraphService
from constellation.workflows.questions.dependencies import get_question_service
from constellation.workflows.questions.service import QuestionService
from constellation.shared.redaction import scrub
from constellation.workflows.sessions.background import spawn_session_task
from constellation.workflows.sessions.dependencies import get_event_log, get_session_jobs
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import Job
from constellation.workflows.sessions.routes import answer_session, session_events
from constellation.workflows.tools.models import ToolServices

router = APIRouter(tags=["chat"])


def _error_response(status: int, code: str, message: str) -> JSONResponse:
    """Standard envelope `{error:{code,message}}`; `detail` carries the same pair like the sessions routes."""
    body = {"code": code, "message": message}
    return JSONResponse({"error": body, "detail": body}, status_code=status)


def _find_chat(jobs: JobStore, chat_id: str):
    job = jobs.get(chat_id)
    return job if job is not None and job.kind == "chat" else None


@router.post("/api/chat", status_code=201)
def create_chat(body: ChatCreate, graph: GraphService = Depends(get_graph_service),
                jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
                questions: QuestionService = Depends(get_question_service)):
    if body.application_id and graph.get_node(body.application_id) is None:
        return _error_response(404, "application_not_found", "application not found")
    title = scrub((body.title or "").strip()) or "New chat"
    job = jobs.create(kind="chat", subject_id=body.application_id, params={"title": title}, layers=(),
                      status="idle")
    return chat_view(jobs, events, questions, job.id)


@router.get("/api/chat")
def list_chats(limit: int = 50, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log)):
    return [_chat_row(events, job) for job in jobs.list(limit=max(1, min(limit, 200)), kind="chat")]


def _chat_row(events: Any, job: Job) -> dict[str, Any]:
    return {"id": job.id, "title": chat_title(events, job.id, job.params.get("title", "")),
            "application_id": job.subject_id, "status": job.status,
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
            "last_message": chat_preview(events, job.id)}


@router.get("/api/chat/suggestions")
def suggestions(graph: GraphService = Depends(get_graph_service)) -> list[dict[str, str]]:
    """Up to four things worth asking, taken from what the graph has and lacks."""
    apps = sorted((n for n in graph.list_nodes(type=NodeType.APPLICATION, limit=200) if not n.tombstoned),
                  key=lambda n: n.name)
    scan = {"label": "Scan a repo", "text": "Scan /repos/"}
    if not apps:
        return [scan, {"label": "What can you do?", "text": "What can you do?"}]
    out = []
    nobody = _first_unowned(graph, apps)
    if nobody:
        out.append({"label": f"Who owns {nobody.name}?", "text": f"Who owns {nobody.name}?"})
    out.append({"label": "Watch logs for errors",
                "text": "Watch my apps' logs for errors every morning and give me a report."})
    out.append({"label": "What is missing?", "text": "Which apps are missing information, and what should we fix first?"})
    out.append(scan)
    return out[:4]


def _first_unowned(graph: GraphService, apps: list[Node]) -> Node | None:
    owned = {e.src for e in graph.list_edges(type=EdgeType.OWNED_BY, limit=1000) if not e.tombstoned}
    return next((a for a in apps if a.id not in owned), None)


@router.get("/api/chat/{chat_id}")
def get_chat(chat_id: str, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
             questions: QuestionService = Depends(get_question_service)):
    if _find_chat(jobs, chat_id) is None:
        return _error_response(404, "chat_not_found", "chat not found")
    return chat_view(jobs, events, questions, chat_id)


@router.post("/api/chat/{chat_id}/messages", status_code=202)
async def send_message(chat_id: str, body: MessageBody, request: Request,
                       jobs: JobStore = Depends(get_session_jobs), runner: ChatRunner = Depends(get_chat_runner)):
    if _find_chat(jobs, chat_id) is None:
        return _error_response(404, "chat_not_found", "chat not found")
    text = body.text.strip()
    if not text:
        return _error_response(422, "empty_message", "message is empty")
    try:
        turn = runner.begin_turn(chat_id, text)
    except TurnInProgress:
        return _error_response(409, "turn_in_progress", "the agent is still working on the previous message")
    _running_turns(request.app)[chat_id] = spawn_session_task(request.app, chat_id, jobs,
                                                              lambda jid: runner.run_turn(jid, turn))
    return {"turn": turn.n}


def _running_turns(app: Any) -> dict[str, asyncio.Task]:
    """The running turn of each chat, so Stop can cancel it."""
    if getattr(app.state, "chat_turns", None) is None:
        app.state.chat_turns = {}
    return app.state.chat_turns


@router.post("/api/chat/{chat_id}/stop")
async def stop_turn(chat_id: str, body: dict[str, Any], request: Request,
                    jobs: JobStore = Depends(get_session_jobs)):
    """Stop the reply being written. The required JSON body keeps other sites' forms from calling this."""
    if _find_chat(jobs, chat_id) is None:
        return _error_response(404, "chat_not_found", "chat not found")
    task = _running_turns(request.app).pop(chat_id, None)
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
    if _find_chat(jobs, chat_id) is None:
        return _error_response(404, "chat_not_found", "chat not found")
    try:
        proposal = services.proposals.get(proposal_id)
    except ProposalNotFound:
        return _error_response(404, "proposal_not_found", "proposal not found")
    if proposal.chat_id != chat_id:
        return _error_response(404, "proposal_not_found", "proposal not found")
    try:
        decided = await runner.decide(chat_id, proposal_id, body.action, body.value, by=body.by)
    except ProposalClosed:
        return _error_response(409, "proposal_closed", "this proposal was already decided")
    except ProposalNotFound:
        return _error_response(404, "proposal_not_found", "proposal not found")
    return decided.model_dump(mode="json")

# events (SSE, never ends for a chat) and answers are the sessions handlers
# events (SSE, never ends for a chat) and answers are the sessions handlers
router.add_api_route("/api/chat/{session_id}/events", session_events, methods=["GET"])
router.add_api_route("/api/chat/{session_id}/answer", answer_session, methods=["POST"])
