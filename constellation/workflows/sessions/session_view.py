"""A job as the API returns it: its row, its open questions and its last event."""

from __future__ import annotations

from typing import Any

from constellation.workflows.questions.models import Question, QuestionStatus
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.http_errors import coded_error
from constellation.workflows.sessions.jobs import JobStore


def open_questions(job_id: str, subject_id: str | None, questions: QuestionService) -> list[Question]:
    return [q for q in questions.list_questions(status=QuestionStatus.OPEN)
            if q.id.startswith(f"ask:{job_id}:")]


def session_view(jobs: JobStore, events: Any, questions: QuestionService, job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise coded_error(404, "session_not_found", "session not found")
    view = job.model_dump(mode="json")
    view["questions"] = [q.model_dump(mode="json") for q in open_questions(job.id, job.subject_id, questions)]
    view["last_seq"] = events.last_seq(job.id)
    return view
