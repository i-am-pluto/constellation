"""Agent runs record an AgentRun, write their transcript through the scrubber and expose it over the API."""

from __future__ import annotations

import asyncio
import os

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.agents.builtin import ensure_builtins
from constellation.agents.runner import run_agent
from constellation.agents.store import AgentStore
from constellation.api.routers import agents as agents_router
from constellation.api.routers import transcripts as transcripts_router
from constellation.graph.migrate import run_migrations
from constellation.harness.base import RunEvent, RunRequest, RunResult
from constellation.harness.transcripts import (MAX_TOOL_RESULT_CHARS, PostgresTranscriptSink, TRUNCATION_MARKER,
                                               list_transcript)

DB_URL = os.environ.get(
    "TRANSCRIPTS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)
SECRET = "token=abc123secretvalue"


@pytest.fixture(scope="module")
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


class EventRuntime:
    """A runtime that emits a fixed list of events and returns a fixed result."""

    name = "fake"

    def __init__(self, events: list[RunEvent], result: RunResult | None = None) -> None:
        self.events = events
        self.result = result or RunResult(ok=True, output="all done", turns=2, cost_usd=0.01, session_id="s1")
        self.requests: list[RunRequest] = []

    async def run(self, request: RunRequest, on_event=None) -> RunResult:
        self.requests.append(request)
        for event in self.events:
            if on_event is not None:
                await on_event(event)
        return self.result


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(agents_router.router)
    app.include_router(transcripts_router.router)
    app.dependency_overrides[agents_router.get_agent_store] = lambda: store
    return TestClient(app)


def test_fake_runtime_records_ordered_scrubbed_rows_and_route_serves_them(store, client):
    runtime = EventRuntime([
        RunEvent(kind="text_delta", data={"text": "all "}),
        RunEvent(kind="tool_use", data={"id": "t1", "name": "mcp__constellation__search_graph",
                                        "input": {"query": SECRET}}),
        RunEvent(kind="tool_result", data={"tool_use_id": "t1", "is_error": False, "text": "y" * 5000}),
        RunEvent(kind="text", data={"text": "all done"}),
        RunEvent(kind="result", data={"subtype": "success"}),
    ])
    run, result = asyncio.run(run_agent(store, runtime, "onboarding", RunRequest(system_prompt="", prompt="look")))
    assert result.ok and run.status == "succeeded" and run.outcome["output"] == "all done"
    rows = client.get(f"/api/agents/runs/{run.id}/transcript").json()
    assert [row["seq"] for row in rows] == list(range(1, 5))
    assert [row["role"] for row in rows] == ["user", "tool_use", "tool_result", "assistant"]
    assert rows[0]["content"]["text"] == "look"
    assert rows[1]["content"]["name"] == "mcp__constellation__search_graph"
    assert "abc123secretvalue" not in str(rows) and "[REDACTED" in rows[1]["content"]["input"]["query"]
    assert len(rows[2]["content"]["text"]) <= MAX_TOOL_RESULT_CHARS + len(TRUNCATION_MARKER) + 10
    assert rows[2]["content"]["text"].endswith(TRUNCATION_MARKER)
    assert rows[3]["content"]["text"] == "all done"


def test_error_event_is_recorded_as_error_row(store):
    runtime = EventRuntime(
        [RunEvent(kind="error", data={"code": "harness_failed", "message": "provider said no"})],
        RunResult(ok=False, error="provider said no", error_code="harness_failed"))
    run, _ = asyncio.run(run_agent(store, runtime, "onboarding", RunRequest(system_prompt="", prompt="go")))
    rows = list_transcript(store.database_url, run.id)
    assert [row["role"] for row in rows] == ["user", "error"]
    assert rows[1]["content"]["code"] == "harness_failed"
    assert run.status == "failed"
    assert run.reason == "provider said no"


def test_unknown_run_404_and_known_run_empty(store, client):
    assert client.get("/api/agents/runs/nope/transcript").status_code == 404
    run = store.create_run("onboarding", "x", "manual")
    response = client.get(f"/api/agents/runs/{run.id}/transcript")
    assert response.status_code == 200 and response.json() == []


def test_sink_seq_gapless_per_run(db_url):
    first, second = PostgresTranscriptSink(db_url, "run-a"), PostgresTranscriptSink(db_url, "run-b")
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DELETE FROM run_transcripts WHERE run_id IN ('run-a','run-b')")
    first.append("user", {"text": "1"})
    second.append("user", {"text": "1"})
    first.append("assistant", {"text": "2"})
    assert [row["seq"] for row in list_transcript(db_url, "run-a")] == [1, 2]
    assert [row["seq"] for row in list_transcript(db_url, "run-b")] == [1]
