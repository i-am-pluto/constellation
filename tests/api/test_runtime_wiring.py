"""T117: the production path hands Onboarding a runtime_factory whose registry includes ask_user."""

from types import SimpleNamespace

from fastapi import FastAPI

from constellation.api import app as app_mod
from constellation.api.routers import graph as graph_router
from constellation.api.routers import onboarding as onboarding_router
from constellation.harness.onboarding.ask import SessionContext
from constellation.harness.onboarding.orchestrator import Onboarding


class FakeRuntime:
    instances: list = []

    def __init__(self, registry, **kw):
        self.registry = registry
        FakeRuntime.instances.append(self)


def _request():
    app = FastAPI()
    app.state.runtime_class = FakeRuntime
    app.state.privacy_gate = object()
    graph = SimpleNamespace(store=SimpleNamespace(database_url="postgresql://unused"))
    app.state.graph_service = graph
    return SimpleNamespace(app=app), graph


def test_factory_receives_session_and_registry_has_ask_user(monkeypatch):
    req, graph = _request()
    monkeypatch.setattr(graph_router, "get_graph_service", lambda request: graph)
    factory = app_mod.get_runtime_factory(req)
    session = SessionContext(broker=object(), events=object(), jobs=object(), questions=object(), job_id="j1")
    rt = factory(session)
    assert isinstance(rt, FakeRuntime) and FakeRuntime.instances[-1] is rt
    assert "ask_user" in rt.registry.names()


def test_runner_passes_factory_to_onboarding():
    graph = SimpleNamespace(store=SimpleNamespace(database_url="postgresql://unused"))
    marker = lambda session: None  # noqa: E731
    runner = onboarding_router.OnboardingRunner(
        graph=graph, agents=object(), runtime=object(), jobs=SimpleNamespace(), scanners=object(), gate=None,
        events=object(), broker=object(), questions=object(), runtime_factory=marker)
    assert runner.onboarding.runtime_factory is marker
    assert onboarding_router.get_runtime_factory() is None


def test_app_wires_factory_override():
    from constellation.api.app import _wire

    app = FastAPI()
    _wire(app)
    assert app.dependency_overrides[onboarding_router.get_runtime_factory] is app_mod.get_runtime_factory
