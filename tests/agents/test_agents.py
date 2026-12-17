import asyncio
import os

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.agents.builtin import ensure_builtins
from constellation.agents.models import AgentDef
from constellation.agents.runner import AgentDisabled, AgentNotFound, run_agent
from constellation.agents.store import AgentStore
from constellation.api.routers import agents as agents_router
from constellation.graph.migrate import run_migrations
from constellation.harness.base import RunResult, RunTask

DB_URL = os.environ.get(
    "AGENTS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55435/constellation_test",
)


class FakeRuntime:
    def __init__(self, result=None, exc=None):
        self.result = result or RunResult(ok=True, output="done", turns=3, cost_usd=0.1)
        self.exc = exc
        self.calls = []

    async def run(self, agent_def, task, *, tools=(), skills=()):
        self.calls.append((agent_def.id, task.instruction))
        if self.exc:
            raise self.exc
        return self.result


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def store(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE agent_runs, agent_defs CASCADE")
    s = AgentStore(db_url)
    ensure_builtins(s)
    return s


def _def(key="debugger", **kw):
    return AgentDef(id=f"agent:{key}", name=key, system_prompt="p", **kw)


def test_onboarding_registered_and_ensure_is_idempotent(store):
    edited = store.get_def("onboarding").model_copy(update={"max_turns": 5})
    store.save_def(edited)
    ensure_builtins(store)
    assert store.get_def("onboarding").max_turns == 5


def test_run_success_records(store):
    rt = FakeRuntime()
    run = asyncio.run(run_agent(store, rt, "onboarding", RunTask(instruction="go")))
    assert (run.status, run.steps, run.cost_usd, run.reason) == ("succeeded", 3, 0.1, None)
    assert run.outcome["output"] == "done" and run.finished_at is not None
    assert store.get_run(run.id) == run


def test_run_failure_and_exception(store):
    r = asyncio.run(
        run_agent(store, FakeRuntime(RunResult(ok=False, error="bad")), "onboarding", RunTask(instruction="x"))
    )
    assert (r.status, r.reason) == ("failed", "bad")
    r = asyncio.run(run_agent(store, FakeRuntime(exc=RuntimeError("boom")), "onboarding", RunTask(instruction="x")))
    assert r.status == "failed" and "boom" in r.reason


def test_caps(store):
    store.save_def(_def(max_turns=2, max_budget_usd=0.05))
    r = asyncio.run(run_agent(store, FakeRuntime(RunResult(ok=True, turns=3, cost_usd=0.01)), "debugger", RunTask(instruction="x")))
    assert r.status == "capped" and "max_turns" in r.reason
    r = asyncio.run(run_agent(store, FakeRuntime(RunResult(ok=True, turns=1, cost_usd=0.5)), "debugger", RunTask(instruction="x")))
    assert r.status == "capped" and "max_budget_usd" in r.reason


def test_missing_and_disabled(store):
    with pytest.raises(AgentNotFound):
        asyncio.run(run_agent(store, FakeRuntime(), "nope", RunTask(instruction="x")))
    store.save_def(_def("off", enabled=False))
    with pytest.raises(AgentDisabled):
        asyncio.run(run_agent(store, FakeRuntime(), "off", RunTask(instruction="x")))


def test_no_schedule_field():
    assert not any(k in AgentDef.model_fields for k in ("cron", "schedule", "interval"))


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(agents_router.router)
    rt = FakeRuntime()
    app.dependency_overrides[agents_router.get_agent_store] = lambda: store
    app.dependency_overrides[agents_router.get_harness_runtime] = lambda: rt
    c = TestClient(app)
    c.rt = rt
    return c


def test_api_flow(client):
    assert [a["id"] for a in client.get("/api/agents").json()] == ["agent:onboarding"]
    body = {"id": "agent:issue-finder", "name": "Issue finder", "system_prompt": "p"}
    assert client.post("/api/agents", json=body).status_code == 201
    assert client.post("/api/agents", json=body).status_code == 409
    r = client.post("/api/agents/issue-finder/run", json={"instruction": "look"})
    assert r.status_code == 200 and r.json()["status"] == "succeeded" and r.json()["trigger"] == "api"
    got = client.get(f"/api/agents/runs/{r.json()['id']}")
    assert got.status_code == 200 and got.json()["steps"] == 3
    assert client.get("/api/agents/runs/missing").status_code == 404
    assert client.post("/api/agents/nope/run", json={"instruction": "x"}).status_code == 404


def test_api_disabled_and_no_runtime(store):
    store.save_def(_def("off", enabled=False))
    app = FastAPI()
    app.include_router(agents_router.router)
    app.dependency_overrides[agents_router.get_agent_store] = lambda: store
    c = TestClient(app)
    assert c.post("/api/agents/off/run", json={"instruction": "x"}).status_code == 503
    app.dependency_overrides[agents_router.get_harness_runtime] = lambda: FakeRuntime()
    assert c.post("/api/agents/off/run", json={"instruction": "x"}).status_code == 409
