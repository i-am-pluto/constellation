"""Agent definitions, caps, run recording and the /api/agents routes."""

from __future__ import annotations

import asyncio
import os

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.agents.runs.builtin import ensure_builtins
from constellation.agents.runs.models import AgentDef
from constellation.agents.runs.exceptions import AgentDisabled, AgentNotFound
from constellation.agents.runs.runner import run_agent
from constellation.agents.runs.store import AgentStore
from constellation.agents.runs import dependencies as agent_dependencies
from constellation.agents.runs import routes as agent_routes
from constellation.harness.runtime import dependencies as harness_dependencies
from constellation.graph.model.migrate import run_migrations
from constellation.harness.runtime.models import RunRequest, RunResult

DB_URL = os.environ.get(
    "AGENTS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)


class FakeRuntime:
    """A runtime that records each RunRequest and returns a fixed result or raises an exception."""

    name = "fake"

    def __init__(self, result: RunResult | None = None, exc: Exception | None = None) -> None:
        self.result = result or RunResult(ok=True, output="done", turns=3, cost_usd=0.1)
        self.exc = exc
        self.requests: list[RunRequest] = []

    async def run(self, request: RunRequest, on_event=None) -> RunResult:
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return self.result


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {exc}")
    return DB_URL


@pytest.fixture
def store(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("TRUNCATE run_transcripts, agent_runs, agent_defs CASCADE")
    agent_store = AgentStore(db_url)
    ensure_builtins(agent_store)
    return agent_store


def request(prompt: str = "go", **overrides) -> RunRequest:
    return RunRequest(system_prompt="", prompt=prompt, **overrides)


def agent_def(key: str = "debugger", **overrides) -> AgentDef:
    values = {"id": f"agent:{key}", "name": key, "system_prompt": "p", **overrides}
    return AgentDef(**values)


def test_onboarding_registered_and_ensure_is_idempotent(store):
    edited = store.get_def("onboarding").model_copy(update={"max_turns": 5})
    store.save_def(edited)
    ensure_builtins(store)
    assert store.get_def("onboarding").max_turns == 5


def test_run_success_records(store):
    runtime = FakeRuntime()
    run, result = asyncio.run(run_agent(store, runtime, "onboarding", request("go")))
    assert result.ok and (run.status, run.steps, run.cost_usd, run.reason) == ("succeeded", 3, 0.1, None)
    assert run.outcome["output"] == "done" and run.finished_at is not None
    assert store.get_run(run.id) == run
    assert runtime.requests[0].prompt == "go"
    assert runtime.requests[0].system_prompt == store.get_def("onboarding").system_prompt
    assert runtime.requests[0].max_turns == store.get_def("onboarding").max_turns


def test_request_overrides_system_prompt_and_model(store):
    store.save_def(agent_def("custom", system_prompt="definition prompt", model="haiku"))
    runtime = FakeRuntime()
    asyncio.run(run_agent(store, runtime, "custom",
                          RunRequest(system_prompt="request prompt", prompt="go", model="sonnet")))
    sent = runtime.requests[0]
    assert sent.system_prompt == "request prompt" and sent.model == "sonnet"
    asyncio.run(run_agent(store, runtime, "custom", request()))
    assert runtime.requests[1].system_prompt == "definition prompt"
    assert runtime.requests[1].model == "haiku"


def test_run_failure_and_exception(store):
    failed, _ = asyncio.run(
        run_agent(store, FakeRuntime(RunResult(ok=False, error="bad")), "onboarding", request("x")))
    assert (failed.status, failed.reason) == ("failed", "bad")
    crashed, _ = asyncio.run(
        run_agent(store, FakeRuntime(exc=RuntimeError("boom")), "onboarding", request("x")))
    assert crashed.status == "failed" and "boom" in crashed.reason


def test_caps(store):
    store.save_def(agent_def(max_turns=2, max_budget_usd=0.05))
    capped, _ = asyncio.run(
        run_agent(store, FakeRuntime(RunResult(ok=True, turns=3, cost_usd=0.01)), "debugger", request("x")))
    assert capped.status == "capped" and "max_turns" in capped.reason
    capped, _ = asyncio.run(
        run_agent(store, FakeRuntime(RunResult(ok=True, turns=1, cost_usd=0.5)), "debugger", request("x")))
    assert capped.status == "capped" and "max_budget_usd" in capped.reason
    capped, _ = asyncio.run(
        run_agent(store, FakeRuntime(RunResult(ok=False, turns=1, error="hit cap", error_code="capped")),
                  "debugger", request("x")))
    assert capped.status == "capped" and capped.reason == "hit cap"


def test_missing_and_disabled(store):
    with pytest.raises(AgentNotFound):
        asyncio.run(run_agent(store, FakeRuntime(), "nope", request()))
    store.save_def(agent_def("off", enabled=False))
    with pytest.raises(AgentDisabled):
        asyncio.run(run_agent(store, FakeRuntime(), "off", request()))


def test_no_schedule_field():
    assert not any(key in AgentDef.model_fields for key in ("cron", "schedule", "interval"))


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(agent_routes.router)
    runtime = FakeRuntime()
    app.dependency_overrides[agent_dependencies.get_agent_store] = lambda: store
    app.dependency_overrides[harness_dependencies.get_harness_runtime] = lambda: runtime
    test_client = TestClient(app)
    test_client.runtime = runtime
    return test_client


def test_api_flow(client):
    assert [agent["id"] for agent in client.get("/api/agents").json()] == ["agent:onboarding"]
    body = {"id": "agent:issue-finder", "name": "Issue finder", "system_prompt": "p"}
    assert client.post("/api/agents", json=body).status_code == 201
    assert client.post("/api/agents", json=body).status_code == 409
    response = client.post("/api/agents/issue-finder/run", json={"prompt": "look"})
    assert response.status_code == 200
    assert response.json()["status"] == "succeeded" and response.json()["trigger"] == "api"
    assert client.runtime.requests[-1].prompt == "look"
    got = client.get(f"/api/agents/runs/{response.json()['id']}")
    assert got.status_code == 200 and got.json()["steps"] == 3
    assert client.get("/api/agents/runs/missing").status_code == 404
    assert client.post("/api/agents/nope/run", json={"instruction": "x"}).status_code == 404
    assert client.post("/api/agents/issue-finder/run", json={}).status_code == 422
    assert client.post("/api/agents/issue-finder/run", json={"instruction": "   "}).status_code == 422


def test_api_instruction_alias(client):
    client.post("/api/agents", json={"id": "agent:helper", "name": "Helper", "system_prompt": "p"})
    response = client.post("/api/agents/helper/run", json={"instruction": "look"})
    assert response.status_code == 200 and client.runtime.requests[-1].prompt == "look"


def test_api_disabled_and_no_runtime(store):
    store.save_def(agent_def("off", enabled=False))
    app = FastAPI()
    app.include_router(agent_routes.router)
    app.dependency_overrides[agent_dependencies.get_agent_store] = lambda: store
    test_client = TestClient(app)
    assert test_client.post("/api/agents/off/run", json={"instruction": "x"}).status_code == 503
    app.dependency_overrides[harness_dependencies.get_harness_runtime] = lambda: FakeRuntime()
    assert test_client.post("/api/agents/off/run", json={"instruction": "x"}).status_code == 409
