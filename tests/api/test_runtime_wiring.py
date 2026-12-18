"""Shared app wiring: one graph, event log, jobs, tools, run tokens, questions and runtime per app."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import agents as agents_router
from constellation.api.routers import graph as graph_router
from constellation.api.routers import onboarding, questions
from constellation.graph.migrate import run_migrations
from constellation.harness.scripted import ScriptedRuntime
from constellation.scanners.registry import ScannerRegistry

DB_URL = os.environ.get(
    "SESSIONS_API_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)
TRUNCATE = (
    "TRUNCATE job_events, run_transcripts, agent_runs, agent_defs, answers, questions, proposals, vendors,"
    " vendor_tokens, jobs, scan_state, graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE"
)


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {exc}")
    return DB_URL


@pytest.fixture
def app(db_url, tmp_path, monkeypatch):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute(TRUNCATE)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path))
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "http://constellation.test")
    agents_router._default_store = None
    app = create_app()
    app.state.harness_runtime = ScriptedRuntime(app.state.run_tokens, app.state.tool_services, scripts=[])
    return app


def request_for(app):
    return SimpleNamespace(app=app)


def test_shared_dependencies_return_app_state_objects(app):
    req = request_for(app)
    graph = app.state.graph_service
    events = onboarding.get_event_log(req)
    assert events is app.state.event_log
    assert onboarding.get_event_log(req) is events
    jobs = onboarding.get_session_jobs(req, events=events)
    assert jobs is app.state.jobs and jobs.events is events
    tokens = onboarding.get_run_tokens(req)
    assert tokens is app.state.run_tokens and onboarding.get_run_tokens(req) is tokens
    services = onboarding.get_tool_services(req, graph=graph)
    assert services is app.state.tool_services
    assert services.graph is graph and services.questions is app.state.questions
    assert services.proposals is app.state.proposals and services.vendors is app.state.vendors
    questions_svc = onboarding.get_question_service(req, graph=graph)
    assert questions_svc is app.state.questions and questions_svc.graph is graph
    runtime = agents_router.get_harness_runtime(req)
    assert runtime is app.state.harness_runtime


def test_get_session_runner_wires_shared_dependencies(app):
    req = request_for(app)
    graph = app.state.graph_service
    runner = onboarding.get_session_runner(
        req, graph=graph, jobs=app.state.jobs, agents=app.state.agents,
        runtime=app.state.harness_runtime, services=app.state.tool_services,
        tokens=app.state.run_tokens, scanners=ScannerRegistry([]), events=app.state.event_log)
    assert isinstance(runner, onboarding.OnboardingRunner)
    ob = runner.onboarding
    assert ob.graph is graph and ob.jobs is app.state.jobs and ob.runtime is app.state.harness_runtime
    assert ob.services is app.state.tool_services and ob.tokens is app.state.run_tokens
    assert ob.base_url == "http://constellation.test" and ob.events is app.state.event_log
    assert ob.scanners.list() == []


def test_onboarding_runner_delegates_run_and_resume(app):
    runner = onboarding.OnboardingRunner(
        graph=app.state.graph_service, agents=app.state.agents, runtime=app.state.harness_runtime,
        jobs=app.state.jobs, services=app.state.tool_services, tokens=app.state.run_tokens,
        base_url="http://constellation.test", events=app.state.event_log)
    calls = []

    async def run(job_id):
        calls.append(("run", job_id))

    async def resume(job_id):
        calls.append(("resume", job_id))

    runner.onboarding = SimpleNamespace(run=run, resume=resume)
    asyncio.run(runner.run("j1"))
    asyncio.run(runner.resume("j2"))
    assert calls == [("run", "j1"), ("resume", "j2")]


def test_wire_overrides_questions_graph_dependency(app):
    assert app.dependency_overrides[questions.get_graph_service] is graph_router.get_graph_service


def test_missing_runtime_is_503(app):
    app.state.harness_runtime = None
    with TestClient(app) as client:
        chat_id = client.post("/api/chat", json={}).json()["id"]
        r = client.post(f"/api/chat/{chat_id}/messages", json={"text": "hello"})
        assert r.status_code == 503 and r.json()["detail"] == "no harness runtime configured"
        r = client.post("/api/agents/agent:onboarding-flow/run", json={"prompt": "hello"})
        assert r.status_code == 503 and r.json()["detail"] == "no harness runtime configured"


def test_request_validation(app, tmp_path):
    with TestClient(app) as client:
        for body in ({}, {"path": str(tmp_path), "repo_url": "https://example.test/a.git"}):
            assert client.post("/api/onboard", json=body).status_code == 422
        r = client.post("/api/onboard", json={"name": "bad", "repo_url": "ftp://example.test/a.git"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_repo_url"
        r = client.post("/api/sessions", json={"name": "bad", "path": "/etc"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "path_outside_repos"
