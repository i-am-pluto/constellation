"""Sessions API (CONTRACTS section 8): start, list, read, stream (SSE), answer, resume.
Shared dependencies live in onboarding.py so app._wire's overrides apply to both routers."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, AsyncIterator, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from constellation.api.routers.onboarding import (SessionRunner, get_broker, get_event_log, get_graph_service,
                                                  get_question_service, get_session_jobs, get_session_runner)
from constellation.graph.models import Edge, EdgeType, Node, edge_id, user_source
from constellation.graph.service import GraphService, GraphValidationError
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.onboarding.orchestrator import seed_graph, validate_repo_url
from constellation.harness.privacy import GraphGrantStore
from constellation.questions.models import Answer, Question, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound, QuestionService
from constellation.sessions.models import TERMINAL_STATES, AskAnswer, JobStatus

router = APIRouter(tags=["sessions"])
log = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15.0  # tests shorten these module constants
POLL_SECONDS = 0.5
END_GRACE_SECONDS = 2.0  # wait this long for the final `state` event after the job row reached an end state
END_STATES = {s.value for s in TERMINAL_STATES} | {JobStatus.INTERRUPTED.value}


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


# ---------------------------------------------------------------- start
class SessionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")
    path: str = Field(min_length=1)
    private_sources: list[str] = Field(default_factory=list)
    user: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")


def resolve_repo_path(path: str) -> str:
    """realpath under CONSTELLATION_REPOS_ROOT (read now, default /repos) or 422 path_outside_repos."""
    root = os.path.realpath(os.environ.get("CONSTELLATION_REPOS_ROOT") or "/repos")
    real = os.path.realpath(path)
    if not Path(real).is_relative_to(root):
        raise _err(422, "path_outside_repos", "path must be inside the repositories root")
    if not os.path.isdir(real):
        raise _err(422, "path_not_directory", "path is not a directory")
    return real


def _spawn(app: Any, job_id: str, jobs: JobStore, coro_fn) -> None:
    """Run in a background task that outlives the request; a strong reference is kept on app.state."""
    tasks: set[asyncio.Task] = getattr(app.state, "session_tasks", None) or set()
    app.state.session_tasks = tasks

    async def guarded() -> None:
        try:
            await coro_fn(job_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the orchestrator handles its own errors; this is the last resort
            log.exception("session %s crashed", job_id)
            try:
                job = jobs.get(job_id)
                if job is not None and job.status in ("queued", "running", "waiting_for_user"):
                    if job.status == "waiting_for_user":
                        jobs.set_status(job_id, "interrupted", error=f"{type(exc).__name__}: {exc}")
                    else:
                        jobs.set_status(job_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                log.exception("could not mark session %s failed", job_id)

    task = asyncio.get_running_loop().create_task(guarded())
    tasks.add(task)
    task.add_done_callback(tasks.discard)


def start_session(app: Any, *, graph: GraphService, jobs: JobStore, runner: SessionRunner, name: str, user: str,
                  path: str | None, repo_url: str | None, private_sources: list[str] | None = None) -> dict[str, str]:
    if path:
        path = resolve_repo_path(path)
    else:
        try:
            validate_repo_url(repo_url or "")
        except ValueError as e:
            raise _err(422, "invalid_repo_url", str(e))
    aliases = [Path(path).name] if path else []
    if repo_url:
        aliases.append(repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git"))
    app_id, repo_id = seed_graph(graph, name=name, user=user, path=path, repo_url=repo_url, aliases=aliases)
    params: dict[str, Any] = {"name": name, "path": path, "repo_url": repo_url, "user": user, "app_id": app_id,
                              "repo_id": repo_id, "aliases": aliases}
    if private_sources:
        params["private_sources"] = list(private_sources)
    job = jobs.create(kind="onboard", subject_id=app_id, params=params)
    _spawn(app, job.id, jobs, runner.run)
    return {"job_id": job.id, "application_id": app_id, "repository_id": repo_id}


@router.post("/api/sessions", status_code=202)
async def create_session(body: SessionRequest, request: Request, graph: GraphService = Depends(get_graph_service),
                         jobs: JobStore = Depends(get_session_jobs),
                         runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    return start_session(request.app, graph=graph, jobs=jobs, runner=runner, name=body.name, user=body.user,
                         path=body.path, repo_url=None, private_sources=body.private_sources)


# ---------------------------------------------------------------- read
def _open_questions(job_id: str, subject_id: str | None, questions: QuestionService) -> list[Question]:
    qs = questions.list_questions(group=f"{subject_id or 'session'}/session", status=QuestionStatus.OPEN)
    return [q for q in qs if q.id.startswith(f"ask:{job_id}:")]


def session_view(jobs: JobStore, events: Any, questions: QuestionService, job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise _err(404, "session_not_found", "session not found")
    view = job.model_dump(mode="json")
    view["questions"] = [q.model_dump(mode="json") for q in _open_questions(job.id, job.subject_id, questions)]
    view["last_seq"] = events.last_seq(job.id)
    return view


@router.get("/api/sessions")
def list_sessions(application_id: str | None = None, limit: int = 50, jobs: JobStore = Depends(get_session_jobs),
                  events: Any = Depends(get_event_log),
                  questions: QuestionService = Depends(get_question_service)) -> list[dict[str, Any]]:
    out = []
    for j in jobs.list(application_id=application_id, limit=max(1, min(limit, 200))):
        v = j.model_dump(mode="json")
        v["questions"] = [q.model_dump(mode="json") for q in _open_questions(j.id, j.subject_id, questions)]
        v["last_seq"] = events.last_seq(j.id)
        out.append(v)
    return out


@router.get("/api/sessions/{session_id}")
def get_session(session_id: str, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
                questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    return session_view(jobs, events, questions, session_id)


# ---------------------------------------------------------------- SSE
def _frame(ev: Any) -> str:
    data = json.dumps(ev.model_dump(mode="json"), separators=(",", ":"))
    return f"id: {ev.seq}\nevent: {ev.type.value}\ndata: {data}\n\n"


def _parse_after(request: Request, after: int | None) -> int:
    if after is not None:
        return max(after, 0)
    raw = request.headers.get("last-event-id", "").strip()
    return int(raw) if raw.isdigit() else 0


async def stream_events(request: Request, jobs: JobStore, events: Any, job_id: str, after: int) -> AsyncIterator[str]:
    cursor, last_write, end_since = after, time.monotonic(), None
    last_state: str | None = None
    while True:
        if await request.is_disconnected():
            return
        job = await asyncio.to_thread(jobs.get, job_id)
        status = job.status if job is not None else None
        chat = job is not None and job.kind == "chat"  # a chat is never terminal: no `end`, the client keeps the stream
        rows = await asyncio.to_thread(events.list_after, job_id, cursor)  # read after status: nothing is missed
        for ev in rows:
            yield _frame(ev)
            cursor, last_write = ev.seq, time.monotonic()
            if ev.type.value == "state":
                last_state = ev.payload.get("status")
        if rows:
            continue
        if not chat and (status is None or status in END_STATES):
            # the status row changes just before its `state` event is appended: give that event a moment
            end_since = end_since or time.monotonic()
            if status is None or last_state == status or time.monotonic() - end_since >= END_GRACE_SECONDS:
                yield "event: end\ndata: {}\n\n"
                return
        else:
            end_since = None
        if time.monotonic() - last_write >= HEARTBEAT_SECONDS:
            yield ": hb\n\n"
            last_write = time.monotonic()
        await asyncio.sleep(POLL_SECONDS)


@router.get("/api/sessions/{session_id}/events")
async def session_events(session_id: str, request: Request, after: int | None = None,
                         jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log)):
    if await asyncio.to_thread(jobs.get, session_id) is None:
        raise _err(404, "session_not_found", "session not found")
    gen = stream_events(request, jobs, events, session_id, _parse_after(request, after))
    return StreamingResponse(gen, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- answer
class AnswerBody(BaseModel):
    question_id: str
    action: Literal["accept", "reject", "edit"]
    value: dict[str, Any] | str | None = None
    answered_by: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")


def _question_event(events: Any, job_id: str, question_id: str) -> dict[str, Any]:
    for ev in events.list_after(job_id, 0):
        if ev.type.value == "question" and ev.payload.get("question_id") == question_id:
            return ev.payload
    return {"kind": "confirm_fact"}


def _close(db_url: str, q: Question, body: AnswerBody, status: QuestionStatus) -> None:
    """Store the answer row and close the question, only if it is still open."""
    with psycopg.connect(db_url) as conn:
        row = conn.execute("UPDATE questions SET status=%s WHERE id=%s AND status='open' RETURNING id",
                           (status.value, q.id)).fetchone()
        if row is None:
            raise _err(409, "question_closed", "question was already answered")
        conn.execute("INSERT INTO answers (question_id, action, value, answered_by) VALUES (%s,%s,%s,%s)",
                     (q.id, body.action, Jsonb(body.value) if body.value is not None else None, body.answered_by))


def _proposed_target(spec: dict[str, Any]) -> tuple[str, str] | None:
    """(kind, graph id) of the node or edge a confirm_fact question proposes, if it proposes one."""
    if isinstance(spec.get("edge"), dict):
        e = spec["edge"]
        return "edge", edge_id(EdgeType(e["type"]), e["src"], e["dst"])
    if isinstance(spec.get("node"), dict) and isinstance(spec["node"].get("id"), str):
        return "node", spec["node"]["id"]
    return None


def _apply_proposed(graph: GraphService, q: Question, body: AnswerBody) -> None:
    """confirm_fact that proposes a node or edge: the answer becomes a locked user fact through GraphService
    (accept/reject on an existing fact go through apply_user_answer; a missing or edited one is upserted)."""
    src = user_source(body.answered_by)
    tgt = _proposed_target(q.proposed)
    assert tgt is not None
    kind, tid = tgt
    store = graph.store
    existing = store.get_node(tid, include_tombstoned=True) if kind == "node" else store.get_edge(
        tid, include_tombstoned=True)
    if body.action != "edit":
        if existing is not None:
            graph.apply_user_answer(tid, body.action, None, user_id=body.answered_by)
        elif body.action == "accept":
            spec = {**q.proposed[kind], "confidence": 1.0, "source": src, "locked": True}
            _upsert(graph, kind, spec, src)
        return
    if not isinstance(body.value, dict) or not isinstance(body.value.get(kind), dict):
        raise ValueError(f"edit needs value {{'{kind}': {{...}}}}")
    _upsert(graph, kind, {**body.value[kind], "confidence": 1.0, "source": src, "locked": True}, src)


def _upsert(graph: GraphService, kind: str, spec: dict[str, Any], src: str) -> None:
    if kind == "edge":
        graph.upsert_edge(Edge(**spec), actor=src)
    else:
        if not spec.get("name") and isinstance(spec.get("id"), str):  # a model may propose a node without a name
            spec = {**spec, "name": spec["id"].partition(":")[2] or spec["id"]}
        graph.upsert_node(Node(**spec), actor=src)


def _validate(kind: str, body: AnswerBody) -> None:
    if kind == "free_text" and (not isinstance(body.value, str) or not body.value.strip()):
        raise _err(422, "bad_answer", "a free_text answer needs value: the text")
    if kind == "privacy_grant" and body.action == "edit":
        raise _err(422, "bad_answer", "a privacy_grant answer is accept or reject")
    if kind == "confirm_fact" and body.value is not None and not isinstance(body.value, dict):
        raise _err(422, "bad_answer", "value must be an object for a fact answer")


def _apply_fact(q: Question, target_id: str | None, body: AnswerBody, graph: GraphService,
                questions: QuestionService) -> None:
    """confirm_fact is always applied here (a live ask_user does not write it unless the question is still open)."""
    db_url = questions.store.database_url
    if target_id:
        questions.answer(Answer(question_id=q.id, action=body.action, value=body.value,
                                answered_by=body.answered_by))
        return
    if _proposed_target(q.proposed) is not None:
        _apply_proposed(graph, q, body)
    _close(db_url, q, body, QuestionStatus.DISMISSED if body.action == "reject" else QuestionStatus.ANSWERED)


def _apply_direct(kind: str, q: Question, body: AnswerBody, graph: GraphService, db_url: str) -> None:
    """No waiter (restart): store the answer ourselves. A live ask_user applies privacy_grant / free_text itself."""
    if kind == "privacy_grant" and body.action == "accept":
        source = q.proposed.get("source")
        if not isinstance(source, str):
            raise _err(422, "bad_answer", "question has no source to grant")
        GraphGrantStore(graph).grant(source, by=body.answered_by)
    _close(db_url, q, body, QuestionStatus.DISMISSED if body.action == "reject" else QuestionStatus.ANSWERED)


@router.post("/api/sessions/{session_id}/answer")
def answer_session(session_id: str, body: AnswerBody, jobs: JobStore = Depends(get_session_jobs),
                   events: Any = Depends(get_event_log), broker=Depends(get_broker),
                   graph: GraphService = Depends(get_graph_service),
                   questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    job = jobs.get(session_id)
    if job is None:
        raise _err(404, "session_not_found", "session not found")
    if not body.question_id.startswith(f"ask:{job.id}:"):
        raise _err(404, "question_not_found", "question does not belong to this session")
    try:
        q = questions.get(body.question_id)
    except QuestionNotFound:
        raise _err(404, "question_not_found", "question not found")
    if q.status != QuestionStatus.OPEN:
        raise _err(409, "question_closed", "question was already answered")
    qev = _question_event(events, job.id, q.id)
    kind = qev.get("kind") or q.proposed.get("_kind") or "confirm_fact"
    _validate(kind, body)
    ans = AskAnswer(question_id=q.id, action=body.action, value=body.value, answered_by=body.answered_by)
    waiting = q.id in broker.pending(job.id)
    try:
        if kind == "confirm_fact":
            _apply_fact(q, qev.get("target_id"), body, graph, questions)
        elif not waiting:
            _apply_direct(kind, q, body, graph, questions.store.database_url)
        if waiting:  # the live ask_user applies privacy_grant / free_text and records the `answer` event
            broker.resolve(q.id, ans)
        else:
            events.append(job.id, "answer", {"question_id": q.id, "action": body.action, "value": body.value})
    except QuestionClosed:
        raise _err(409, "question_closed", "question was already answered")
    except (ValueError, GraphValidationError) as e:
        raise _err(422, "bad_answer", str(e))
    return questions.get(q.id).model_dump(mode="json")


# ---------------------------------------------------------------- resume
@router.post("/api/sessions/{session_id}/resume", status_code=202)
async def resume_session(session_id: str, request: Request, jobs: JobStore = Depends(get_session_jobs),
                         runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    job = jobs.get(session_id)
    if job is None:
        raise _err(404, "session_not_found", "session not found")
    if job.kind == "chat":  # nothing to re-run: an interrupted chat just goes back to idle
        if job.status == JobStatus.INTERRUPTED.value:
            jobs.set_status(job.id, "idle")
        return {"job_id": job.id}
    if job.status != JobStatus.INTERRUPTED.value:
        raise _err(409, "not_resumable", f"only an interrupted session can be resumed (status is {job.status})")
    try:
        jobs.set_status(job.id, "running")  # interrupted -> running; a second resume loses the race and gets 409
    except ValueError:
        raise _err(409, "not_resumable", "session is no longer interrupted")
    _spawn(request.app, job.id, jobs, runner.resume)
    return {"job_id": job.id}
