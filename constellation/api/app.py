"""FastAPI app factory. Auto-discovers constellation/api/routers/*.py exposing `router`."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import pkgutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from constellation.ui import words
from constellation.config import allowed_hosts, get_settings

UI_DIR = Path(__file__).resolve().parent.parent / "ui"


def discover_routers() -> list[str]:
    from constellation.api import routers as pkg

    return sorted(m.name for m in pkgutil.iter_modules(pkg.__path__) if not m.name.startswith("_"))


def _wire(app: FastAPI) -> None:
    """Make every router's overridable graph dependency resolve to the one shared GraphService."""
    from constellation.api.routers import graph, questions

    app.dependency_overrides[questions.get_graph_service] = graph.get_graph_service


def _start_scan_callback(app: FastAPI, graph: Any, jobs: Any, agents: Any, services: Any, tokens: Any,
                         events: Any) -> Any:
    """A synchronous callback for the `start_scan` chat tool: start an onboarding job in the background."""
    from constellation.api.routers import sessions
    from constellation.api.routers.onboarding import OnboardingRunner, get_base_url
    from constellation.onboarding.orchestrator import check_scan_target

    def start_scan(path: str, name: str | None = None) -> str:
        scan_name = (name or Path(path).name).strip()
        if not scan_name:
            raise ValueError("name is required")
        check_scan_target(graph, name=scan_name, path=path)
        loop = getattr(app.state, "loop", None)
        if loop is None:
            raise ValueError("the server is not running yet")

        async def _start() -> dict[str, str]:
            runtime = getattr(app.state, "harness_runtime", None)
            if runtime is None:
                raise ValueError("no harness runtime configured")
            runner = OnboardingRunner(graph=graph, agents=agents, runtime=runtime, jobs=jobs, services=services,
                                      tokens=tokens, base_url=get_base_url(), events=events)
            return sessions.start_session(app, graph=graph, jobs=jobs, runner=runner, name=scan_name,
                                          user="local", path=path, repo_url=None)

        try:
            result = asyncio.run_coroutine_threadsafe(_start(), loop).result(timeout=15)
        except HTTPException as exc:
            detail = exc.detail
            message = detail.get("message") if isinstance(detail, dict) else str(detail)
            raise ValueError(message) from None
        return result["job_id"]

    return start_scan


def _schedule_loops(app: FastAPI, services: Any, agents: Any, events: Any) -> None:
    """Run the loop scheduler for as long as the app is up."""
    from constellation.api.routers.onboarding import get_base_url
    from constellation.loops.runner import LoopRunner
    from constellation.loops.scheduler import Scheduler

    outer = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a: Any):
        runner = LoopRunner(graph=services.graph, loops=services.loops, runtime=a.state.harness_runtime,
                            services=services, tokens=a.state.run_tokens, base_url=get_base_url(), agents=agents,
                            events=events)
        a.state.scheduler = scheduler = Scheduler(services.loops, runner)
        async with outer(a) as state:
            scheduler.recover()
            task = asyncio.create_task(scheduler.forever())
            try:
                yield state
            finally:
                task.cancel()

    app.router.lifespan_context = lifespan


def create_app() -> FastAPI:
    app = FastAPI(title="Constellation")
    app.state.settings = get_settings()
    hosts = allowed_hosts()
    if hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.state.templates = Jinja2Templates(directory=str(UI_DIR / "templates"))
    app.state.templates.env.filters.update(ago=words.ago, sure=words.sure)
    app.state.backstage_repo_root = app.state.settings.backstage_repo_root  # None = writes refused

    from constellation.harness.select import runtime_from_env
    from constellation.tools.run_tokens import RunTokens

    app.state.harness_runtime = runtime_from_env()
    app.state.run_tokens = RunTokens()

    url = app.state.settings.database_url
    if url:
        from constellation.agents.store import AgentStore
        from constellation.agents.builtin import ensure_builtins
        from constellation.chat.proposals import ProposalService
        from constellation.graph.migrate import run_migrations
        from constellation.graph.service import GraphService
        from constellation.graph.store import PostgresGraphStore
        from constellation.loops.store import LoopStore
        from constellation.onboarding.jobs import JobStore
        from constellation.questions.service import QuestionService
        from constellation.sessions.store import PostgresEventLog
        from constellation.tools.server import ToolServices, mount_tools
        from constellation.vendors.store import VendorStore

        run_migrations(url)
        graph = GraphService(PostgresGraphStore(url))
        events = PostgresEventLog(url)
        jobs = JobStore(url, events=events)
        jobs.sweep_interrupted()  # jobs left running by a dead process
        agents = AgentStore(url)
        ensure_builtins(agents)
        questions = QuestionService(graph)
        proposals = ProposalService(url)
        vendors = VendorStore(url)
        services = ToolServices(graph=graph, questions=questions, proposals=proposals, vendors=vendors)
        services.loops = LoopStore(url)
        services.start_scan = _start_scan_callback(app, graph, jobs, agents, services, app.state.run_tokens, events)

        app.state.graph_service = graph
        app.state.event_log = events
        app.state.jobs = jobs
        app.state.agents = agents
        app.state.questions = questions
        app.state.proposals = proposals
        app.state.vendors = vendors
        app.state.tool_services = services
        mount_tools(app, services, app.state.run_tokens)
        _schedule_loops(app, services, agents, events)

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/chat")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    for name in discover_routers():
        mod = importlib.import_module(f"constellation.api.routers.{name}")
        router = getattr(mod, "router", None)
        if router is not None:
            app.include_router(router)

    _wire(app)
    app.mount("/static", StaticFiles(directory=str(UI_DIR / "static"), check_dir=False), name="static")
    return app
