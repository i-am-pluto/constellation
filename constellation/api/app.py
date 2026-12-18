"""FastAPI app factory. Auto-discovers constellation/api/routers/*.py exposing `router`."""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from constellation.config import get_settings

UI_DIR = Path(__file__).resolve().parent.parent / "ui"
MODEL_ID = "claude"  # appears in the source of model-written facts: model:claude:<path>


def discover_routers() -> list[str]:
    from constellation.api import routers as pkg

    return sorted(m.name for m in pkgutil.iter_modules(pkg.__path__) if not m.name.startswith("_"))


def get_privacy_gate(request: Request):
    """The one PrivacyGate for this app: grants live in the graph, so answering `grant:<source>` takes effect."""
    from constellation.api.routers.graph import get_graph_service
    from constellation.harness.privacy import GraphGrantStore, PrivacyGate

    gate = getattr(request.app.state, "privacy_gate", None)
    if gate is None:
        gate = request.app.state.privacy_gate = PrivacyGate(GraphGrantStore(get_graph_service(request)))
    return gate


class LazyRuntime:
    """A runtime that builds ToolRegistrySDKRuntime on first run, so the app starts without a model key
    and the SDK is only imported when an agent actually runs."""

    def __init__(self, build) -> None:
        self._build, self._rt = build, None

    async def run(self, *args, **kwargs):
        if self._rt is None:
            self._rt = self._build()
        return await self._rt.run(*args, **kwargs)


def get_harness_runtime(request: Request) -> LazyRuntime:
    from constellation.api.routers.graph import get_graph_service
    from constellation.harness.onboarding.tools import onboarding_registry
    from constellation.harness.runtime import ToolRegistrySDKRuntime

    rt = getattr(request.app.state, "harness_runtime", None)
    if rt is None:
        graph, gate = get_graph_service(request), get_privacy_gate(request)
        rt = request.app.state.harness_runtime = LazyRuntime(
            lambda: ToolRegistrySDKRuntime(onboarding_registry(graph, model_id=MODEL_ID, gate=gate)))
    return rt


def get_runtime_factory(request: Request):
    """`runtime_factory(session) -> runtime` for Onboarding: a per-job runtime whose registry has `ask_user`."""
    from constellation.api.routers.graph import get_graph_service
    from constellation.harness.onboarding.tools import onboarding_registry

    graph, gate = get_graph_service(request), get_privacy_gate(request)
    cls = getattr(request.app.state, "runtime_class", None)
    if cls is None:
        from constellation.harness.runtime import ToolRegistrySDKRuntime as cls

    def factory(session):
        return cls(onboarding_registry(graph, session=session, model_id=MODEL_ID, gate=gate))

    return factory


def get_chat_runtime_factory(request: Request):
    """`runtime_factory(session) -> runtime` for ChatRunner: per-turn runtime with the chat tools and `ask_user`."""
    from constellation.api.routers.graph import get_graph_service
    from constellation.harness.chat.runner import chat_tool_registry

    graph, gate = get_graph_service(request), get_privacy_gate(request)
    cls = getattr(request.app.state, "runtime_class", None)
    if cls is None:
        from constellation.harness.runtime import ToolRegistrySDKRuntime as cls

    def factory(session):
        return cls(chat_tool_registry(graph, session=session, model_id=MODEL_ID, gate=gate))

    return factory


def _wire(app: FastAPI) -> None:
    """Make every router's overridable dependency resolve to one shared instance."""
    from constellation.api.routers import agents, chat, graph, onboarding, questions

    for mod in (onboarding, questions):  # routers with their own zero-arg get_graph_service
        app.dependency_overrides[mod.get_graph_service] = graph.get_graph_service
    app.dependency_overrides[agents.get_harness_runtime] = get_harness_runtime
    app.dependency_overrides[onboarding.get_runtime_factory] = get_runtime_factory
    app.dependency_overrides[chat.get_chat_runtime_factory] = get_chat_runtime_factory
    app.dependency_overrides[onboarding.get_privacy_gate] = get_privacy_gate


def create_app() -> FastAPI:
    app = FastAPI(title="Constellation")
    app.state.settings = get_settings()
    app.state.templates = Jinja2Templates(directory=str(UI_DIR / "templates"))
    app.state.backstage_repo_root = app.state.settings.backstage_repo_root  # None = writes refused
    url = app.state.settings.database_url
    if url:
        from constellation.graph.migrate import run_migrations
        from constellation.graph.service import GraphService
        from constellation.graph.store import PostgresGraphStore

        run_migrations(url)
        app.state.graph_service = GraphService(PostgresGraphStore(url))

        from constellation.harness.onboarding.jobs import JobStore
        from constellation.sessions.broker import SessionBroker
        from constellation.sessions.store import PostgresEventLog

        app.state.event_log = PostgresEventLog(url)
        app.state.session_broker = SessionBroker()
        JobStore(url, app.state.event_log).sweep_interrupted()  # jobs left running by a dead process

        from constellation.chat.proposals import ProposalService
        from constellation.questions.service import QuestionService
        from constellation.tools.run_tokens import RunTokens
        from constellation.tools.server import ToolServices, mount_tools
        from constellation.vendors.store import VendorStore

        # The tools every agent run reaches over MCP at /mcp, whichever harness mode runs it.
        mount_tools(app, ToolServices(graph=app.state.graph_service, questions=QuestionService(app.state.graph_service),
                                      proposals=ProposalService(url), vendors=VendorStore(url)), RunTokens())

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
