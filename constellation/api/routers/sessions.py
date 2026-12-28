"""Sessions API: start, list, read, stream (SSE), answer and resume onboarding jobs and chats.

A chat is a resumed/streaming job whose events live in the same log; the answer route applies a question's
answer through `QuestionService` and records an `answer` event. Shared dependencies live in onboarding.py."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from constellation.api.routers.onboarding import (SessionRunner, get_event_log, get_graph_service,
                                                    get_question_service, get_session_jobs, get_session_runner)
from constellation.graph.service import GraphService, GraphValidationError
from constellation.onboarding.jobs import JobStore
from constellation.onboarding.orchestrator import seed_graph
from constellation.questions.models import Answer, Question, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound, QuestionService
from constellation.safe_files import validate_repo_url
from constellation.sessions.models import TERMINAL_STATES, JobStatus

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


def _spawn(app: Any, job_id: str, jobs: JobStore, coro_fn) -> asyncio.Task:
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
                if job is not None and job.status in ("queued", "running"):
                    if job.kind == "chat":
                        jobs.set_status(job_id, "idle")
                        if jobs.events is not None:
                            jobs.events.append(job_id, "error", {
                                "code": "turn_failed", "message": f"{type(exc).__name__}: {exc}"})
                    else:
                        jobs.set_status(job_id, "failed", error=f"{type(exc).__name__}: {exc}")
            except Exception:
                log.exception("could not mark session %s failed", job_id)

    task = asyncio.get_running_loop().create_task(guarded())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task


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
async def create_session(body: SessionRequest, request: Request,
                         graph: GraphService = Depends(get_graph_service),
                         jobs: JobStore = Depends(get_session_jobs),
                         runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    return start_session(request.app, graph=graph, jobs=jobs, runner=runner, name=body.name, user=body.user,
                         path=body.path, repo_url=None, private_sources=body.private_sources)


# ---------------------------------------------------------------- read
def _open_questions(job_id: str, subject_id: str | None, questions: QuestionService) -> list[Question]:
    return [q for q in questions.list_questions(status=QuestionStatus.OPEN)
            if q.id.startswith(f"ask:{job_id}:")]


def session_view(jobs: JobStore, events: Any, questions: QuestionService, job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise _err(404, "session_not_found", "session not found")
    view = job.model_dump(mode="json")
    view["questions"] = [q.model_dump(mode="json") for q in _open_questions(job.id, job.subject_id, questions)]
    view["last_seq"] = events.last_seq(job.id)
    return view


@router.get("/api/sessions")
def list_sessions(application_id: str | None = None, limit: int = 50,
                  jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
                  questions: QuestionService = Depends(get_question_service)) -> list[dict[str, Any]]:
    out = []
    for j in jobs.list(application_id=application_id, limit=max(1, min(limit, 200))):
        v = j.model_dump(mode="json")
        v["questions"] = [q.model_dump(mode="json") for q in _open_questions(j.id, j.subject_id, questions)]
        v["last_seq"] = events.last_seq(j.id)
        out.append(v)
    return out


@router.get("/api/sessions/{session_id}")
def get_session(session_id: str, jobs: JobStore = Depends(get_session_jobs),
                events: Any = Depends(get_event_log),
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


@router.post("/api/sessions/{session_id}/answer")
def answer_session(session_id: str, body: AnswerBody, jobs: JobStore = Depends(get_session_jobs),
                   events: Any = Depends(get_event_log),
                   questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    job = jobs.get(session_id)
    if job is None:
        raise _err(404, "session_not_found", "session not found")
    if body.question_id.startswith("ask:") and not body.question_id.startswith(f"ask:{job.id}:"):
        raise _err(404, "question_not_found", "question does not belong to this session")
    try:
        question, _target = questions.answer(Answer(question_id=body.question_id, action=body.action,
                                                    value=body.value, answered_by=body.answered_by))
    except QuestionNotFound:
        raise _err(404, "question_not_found", "question not found")
    except QuestionClosed:
        raise _err(409, "question_closed", "question was already answered")
    except (ValueError, GraphValidationError) as exc:
        raise _err(422, "bad_answer", str(exc))
    events.append(job.id, "answer", {"question_id": question.id, "action": body.action, "value": body.value})
    return question.model_dump(mode="json")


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
