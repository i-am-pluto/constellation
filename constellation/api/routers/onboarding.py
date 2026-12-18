"""Onboarding routes and the shared dependencies of the HTTP API.

`POST /api/onboard` and `GET /api/jobs/{id}` are aliases of the sessions routes. The dependency functions
here resolve to one shared object per app (graph, event log, jobs, questions, tool services, run tokens),
so the chat, onboarding and sessions routes always work with the same state.
"""

from __future__ import annotations

import inspect
from typing import Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from constellation.agents.store import AgentStore
from constellation.api.routers.agents import get_agent_store, get_harness_runtime
from constellation.api.routers.graph import get_graph_service
from constellation.config import get_settings
from constellation.graph.service import GraphService
from constellation.onboarding.jobs import JobStore
from constellation.questions.service import QuestionService
from constellation.scanners.registry import ScannerRegistry
from constellation.tools.run_tokens import RunTokens
from constellation.tools.server import ToolServices

router = APIRouter(tags=["onboarding"])


def _require_database_url() -> str:
    url = get_settings().database_url
    if not url:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return url


def get_event_log(request: Request) -> Any:
    """The app's event log; built from DATABASE_URL when the app was created without a database."""
    log = getattr(request.app.state, "event_log", None)
    if log is not None:
        return log
    from constellation.sessions.store import PostgresEventLog

    log = PostgresEventLog(_require_database_url())
    request.app.state.event_log = log
    return log


def get_session_jobs(request: Request, events: Any = Depends(get_event_log)) -> JobStore:
    """The app's job store, with the shared event log attached."""
    jobs = getattr(request.app.state, "jobs", None)
    if jobs is not None:
        return jobs
    jobs = JobStore(_require_database_url(), events=events)
    request.app.state.jobs = jobs
    return jobs


def get_scanner_registry() -> ScannerRegistry | None:
    return None  # None = discover()


def get_question_service(request: Request, graph: GraphService = Depends(get_graph_service)) -> QuestionService:
    shared = getattr(request.app.state, "questions", None)
    if shared is not None and shared.graph is graph:
        return shared
    return QuestionService(graph)


def get_tool_services(request: Request, graph: GraphService = Depends(get_graph_service)) -> ToolServices:
    """The services the MCP tools use; shared with the `/mcp` server mounted by the app."""
    shared = getattr(request.app.state, "tool_services", None)
    if shared is not None:
        return shared
    from constellation.chat.proposals import ProposalService
    from constellation.vendors.store import VendorStore

    url = graph.store.database_url
    shared = ToolServices(graph=graph, questions=QuestionService(graph), proposals=ProposalService(url),
                          vendors=VendorStore(url))
    request.app.state.tool_services = shared
    return shared


def get_run_tokens(request: Request) -> RunTokens:
    tokens = getattr(request.app.state, "run_tokens", None)
    if tokens is None:
        tokens = request.app.state.run_tokens = RunTokens()
    return tokens


def get_base_url() -> str:
    """Where the harness reaches `/mcp`: `CONSTELLATION_INTERNAL_URL` (loopback, when the harness runs on the
    same machine) or else the public URL of this app."""
    import os

    from constellation.vendors.oauth import public_url

    return (os.environ.get("CONSTELLATION_INTERNAL_URL") or public_url()).rstrip("/")


class SessionRunner(Protocol):
    async def run(self, job_id: str) -> None: ...

    async def resume(self, job_id: str) -> None: ...


class OnboardingRunner:
    """Runs onboarding jobs through a fresh `Onboarding` object built from the shared dependencies."""

    def __init__(self, **deps: Any) -> None:
        from constellation.onboarding.orchestrator import Onboarding

        accepted = inspect.signature(Onboarding.__init__).parameters
        self.onboarding = Onboarding(**{k: v for k, v in deps.items() if k in accepted})

    async def run(self, job_id: str) -> None:
        await self.onboarding.run(job_id)

    async def resume(self, job_id: str) -> None:
        await self.onboarding.resume(job_id)


def get_session_runner(request: Request, graph: GraphService = Depends(get_graph_service),
                       jobs: JobStore = Depends(get_session_jobs),
                       agents: AgentStore = Depends(get_agent_store),
                       runtime: Any = Depends(get_harness_runtime),
                       services: ToolServices = Depends(get_tool_services),
                       tokens: RunTokens = Depends(get_run_tokens),
                       scanners: ScannerRegistry | None = Depends(get_scanner_registry),
                       events: Any = Depends(get_event_log)) -> SessionRunner:
    return OnboardingRunner(graph=graph, agents=agents, runtime=runtime, jobs=jobs, services=services,
                            tokens=tokens, base_url=get_base_url(), scanners=scanners, events=events)


class OnboardRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")
    path: str | None = None
    repo_url: str | None = None
    user: str = Field(default="local", pattern=r"^[A-Za-z0-9_.@-]+$")

    @model_validator(mode="after")
    def _one_source(self) -> "OnboardRequest":
        if bool(self.path) == bool(self.repo_url):
            raise ValueError("give exactly one of path or repo_url")
        return self


@router.post("/api/onboard", status_code=202)
async def onboard(body: OnboardRequest, request: Request,
                  graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                  runner: SessionRunner = Depends(get_session_runner)) -> dict[str, str]:
    from constellation.api.routers import sessions

    return sessions.start_session(request.app, graph=graph, jobs=jobs, runner=runner, name=body.name,
                                  user=body.user, path=body.path, repo_url=body.repo_url)


@router.get("/api/jobs/{job_id}")
def get_job(job_id: str, jobs: JobStore = Depends(get_session_jobs), events: Any = Depends(get_event_log),
            questions: QuestionService = Depends(get_question_service)) -> dict[str, Any]:
    from constellation.api.routers import sessions

    return sessions.session_view(jobs, events, questions, job_id)
