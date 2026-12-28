"""Start and resume onboarding.

`POST /api/onboard` and `GET /api/jobs/{id}` are aliases of the sessions routes.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService
from constellation.workflows.onboarding.dependencies import get_session_runner
from constellation.workflows.onboarding.ports import SessionRunner
from constellation.workflows.onboarding.schemas import OnboardRequest, SessionRequest
from constellation.workflows.onboarding.start_session import start_session
from constellation.workflows.questions.dependencies import get_question_service
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.background import spawn_session_task
from constellation.workflows.sessions.dependencies import get_event_log, get_session_jobs
from constellation.workflows.sessions.http_errors import coded_error
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import JobStatus
from constellation.workflows.sessions.session_view import session_view

router = APIRouter(tags=["onboarding"])


@router.post("/api/onboard", status_code=202)
async def onboard(body: OnboardRequest, request: Request,
                  graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                  runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    return start_session(request.app, graph=graph, jobs=jobs, runner=runner, name=body.name,
                                  user=body.user, path=body.path, repo_url=body.repo_url)


@router.get("/api/jobs/{job_id}")
def get_job(job_id: str, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
            questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    return session_view(jobs, events, questions, job_id)


@router.post("/api/sessions", status_code=202)
async def create_session(body: SessionRequest, request: Request,
                         graph: GraphService = Depends(get_graph_service),
                         jobs: JobStore = Depends(get_session_jobs),
                         runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    return start_session(request.app, graph=graph, jobs=jobs, runner=runner, name=body.name, user=body.user,
                         path=body.path, repo_url=None, private_sources=body.private_sources)


@router.post("/api/sessions/{session_id}/resume", status_code=202)
async def resume_session(session_id: str, request: Request, jobs: JobStore = Depends(get_session_jobs),
                         runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    job = jobs.get(session_id)
    if job is None:
        raise coded_error(404, "session_not_found", "session not found")
    if job.kind == "chat":  # nothing to re-run: an interrupted chat just goes back to idle
        if job.status == JobStatus.INTERRUPTED.value:
            jobs.set_status(job.id, "idle")
        return {"job_id": job.id}
    if job.status != JobStatus.INTERRUPTED.value:
        raise coded_error(409, "not_resumable", f"only an interrupted session can be resumed (status is {job.status})")
    try:
        jobs.set_status(job.id, "running")  # interrupted -> running; a second resume loses the race and gets 409
    except ValueError:
        raise coded_error(409, "not_resumable", "session is no longer interrupted")
    spawn_session_task(request.app, job.id, jobs, runner.resume)
    return {"job_id": job.id}
