"""POST /api/onboard, GET /api/jobs/{id}: aliases of the sessions routes (same code path, see sessions.py).
Also holds the dependencies shared with sessions.py. All are overridable via app.dependency_overrides."""

from __future__ import annotations

import inspect
from typing import Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from constellation.agents.store import AgentStore
from constellation.api.routers.agents import get_agent_store, get_harness_runtime
from constellation.config import get_settings
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore
from constellation.harness.base import ToolRegistryRuntime
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.privacy import PrivacyGate
from constellation.questions.service import QuestionService
from constellation.scanners.registry import ScannerRegistry
from constellation.sessions.broker import SessionBroker
from constellation.sessions.store import PostgresEventLog

router = APIRouter(tags=["onboarding"])


def get_graph_service() -> GraphService:
    url = get_settings().database_url
    if not url:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return GraphService(PostgresGraphStore(url))


def get_job_store(graph: GraphService = Depends(get_graph_service)) -> JobStore:
    return JobStore(graph.store.database_url)


def get_scanner_registry() -> ScannerRegistry | None:
    return None  # None = discover()


def get_privacy_gate() -> PrivacyGate | None:
    """Override with the gate shared with the harness tool registry so pending opt-ins surface as questions."""
    return None


def get_session_jobs(jobs: JobStore = Depends(get_job_store)) -> JobStore:
    """The job store with an event log attached, so every status change writes a `state` event."""
    if jobs.events is not None:
        return jobs
    return JobStore(jobs.database_url, events=PostgresEventLog(jobs.database_url))


def get_event_log(jobs: JobStore = Depends(get_session_jobs)) -> Any:
    return jobs.events


def get_broker(request: Request) -> SessionBroker:
    """One in-process broker per app; ask_user awaits its futures, the answer route resolves them."""
    broker = getattr(request.app.state, "session_broker", None)
    if broker is None:
        broker = request.app.state.session_broker = SessionBroker()
    return broker


def get_runtime_factory() -> Any:
    """Overridden by the app (`api.app.get_runtime_factory`); None keeps the shared runtime (no ask_user)."""
    return None


def get_question_service(graph: GraphService = Depends(get_graph_service)) -> QuestionService:
    return QuestionService(graph)


class SessionRunner(Protocol):
    async def run(self, job_id: str) -> None: ...

    async def resume(self, job_id: str) -> None: ...


class OnboardingRunner:
    """Default runner: builds the orchestrator, passing the session collaborators it accepts."""

    def __init__(self, **deps: Any) -> None:
        from constellation.harness.onboarding.orchestrator import Onboarding

        accepted = inspect.signature(Onboarding.__init__).parameters
        self.onboarding = Onboarding(**{k: v for k, v in deps.items() if k in accepted})

    async def run(self, job_id: str) -> None:
        await self.onboarding.run(job_id)

    async def resume(self, job_id: str) -> None:
        await self.onboarding.resume(job_id)


def get_session_runner(graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                       agents: AgentStore = Depends(get_agent_store),
                       runtime: ToolRegistryRuntime = Depends(get_harness_runtime),
                       scanners: ScannerRegistry | None = Depends(get_scanner_registry),
                       gate: PrivacyGate | None = Depends(get_privacy_gate),
                       events: Any = Depends(get_event_log), broker: SessionBroker = Depends(get_broker),
                       questions: QuestionService = Depends(get_question_service),
                       runtime_factory: Any = Depends(get_runtime_factory)) -> SessionRunner:
    return OnboardingRunner(graph=graph, agents=agents, runtime=runtime, jobs=jobs, scanners=scanners, gate=gate,
                            events=events, broker=broker, questions=questions, runtime_factory=runtime_factory)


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
