"""Sessions API: list, read, stream (SSE) and answer onboarding jobs and chats.

A chat is a resumed/streaming job whose events live in the same log; the answer route applies a question's
answer through `QuestionService` and records an `answer` event. Starting and resuming live in onboarding.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from constellation.graph.model.exceptions import GraphValidationError
from constellation.workflows.questions.dependencies import get_question_service
from constellation.workflows.questions.exceptions import QuestionClosed, QuestionNotFound
from constellation.workflows.questions.models import Answer
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.dependencies import get_event_log, get_session_jobs
from constellation.workflows.sessions.event_stream import parse_after, stream_events
from constellation.workflows.sessions.http_errors import coded_error
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.schemas import AnswerBody
from constellation.workflows.sessions.session_view import open_questions, session_view

router = APIRouter(tags=["sessions"])


@router.get("/api/sessions")
def list_sessions(application_id: str | None = None, limit: int = 50,
                  jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
                  questions: QuestionService = Depends(get_question_service)) -> list[dict[str, Any]]:
    out = []
    for j in jobs.list(application_id=application_id, limit=max(1, min(limit, 200))):
        v = j.model_dump(mode="json")
        v["questions"] = [q.model_dump(mode="json") for q in open_questions(j.id, j.subject_id, questions)]
        v["last_seq"] = events.last_seq(j.id)
        out.append(v)
    return out


@router.get("/api/sessions/{session_id}")
def get_session(session_id: str, jobs: JobStore = Depends(get_session_jobs),
                events: Any = Depends(get_event_log),
                questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    return session_view(jobs, events, questions, session_id)


@router.get("/api/sessions/{session_id}/events")
async def session_events(session_id: str, request: Request, after: int | None = None,
                         jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log)):
    if await asyncio.to_thread(jobs.get, session_id) is None:
        raise coded_error(404, "session_not_found", "session not found")
    gen = stream_events(request, jobs, events, session_id, parse_after(request, after))
    return StreamingResponse(gen, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/sessions/{session_id}/answer")
def answer_session(session_id: str, body: AnswerBody, jobs: JobStore = Depends(get_session_jobs),
                   events: Any = Depends(get_event_log),
                   questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    job = jobs.get(session_id)
    if job is None:
        raise coded_error(404, "session_not_found", "session not found")
    if body.question_id.startswith("ask:") and not body.question_id.startswith(f"ask:{job.id}:"):
        raise coded_error(404, "question_not_found", "question does not belong to this session")
    try:
        question, _target = questions.answer(Answer(question_id=body.question_id, action=body.action,
                                                    value=body.value, answered_by=body.answered_by))
    except QuestionNotFound:
        raise coded_error(404, "question_not_found", "question not found")
    except QuestionClosed:
        raise coded_error(409, "question_closed", "question was already answered")
    except (ValueError, GraphValidationError) as exc:
        raise coded_error(422, "bad_answer", str(exc))
    events.append(job.id, "answer", {"question_id": question.id, "action": body.action, "value": body.value})
    return question.model_dump(mode="json")
