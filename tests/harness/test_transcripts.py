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
from constellation.harness.base import RunTask, ToolSpec
from constellation.harness.runtime import ToolRegistrySDKRuntime
from constellation.harness.stub import StubRuntime, StubStep
from constellation.harness.tools import ToolRegistry
from constellation.harness.transcripts import MAX_TOOL_RESULT_CHARS, PostgresTranscriptSink, list_transcript

DB_URL = os.environ.get(
    "TRANSCRIPTS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)
SECRET = "token=abc123secretvalue"


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def store(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE run_transcripts, agent_runs, agent_defs CASCADE")
    s = AgentStore(db_url)
    ensure_builtins(s)
    return s


@pytest.fixture
def registry():
    reg = ToolRegistry()
    reg.register(ToolSpec(name="echo", description="echo"), lambda a: {"echo": a, "big": "x" * 5000})
    return reg


@pytest.fixture
def client(store):
    app = FastAPI()
    app.include_router(agents_router.router)
    app.include_router(transcripts_router.router)
    app.dependency_overrides[agents_router.get_agent_store] = lambda: store
    return TestClient(app)


def test_stub_run_writes_ordered_scrubbed_rows_and_route_serves_them(store, registry, client):
    rt = StubRuntime(registry, [StubStep(tool="echo", args={"note": SECRET}),
                                StubStep(tool="echo", args={"note": "plain"})], output="all done")
    run = asyncio.run(run_agent(store, rt, "onboarding", RunTask(instruction="look around")))
    rows = client.get(f"/api/agents/runs/{run.id}/transcript").json()
    assert [r["seq"] for r in rows] == list(range(1, 7))
    assert [r["role"] for r in rows] == ["user", "tool_use", "tool_result", "tool_use", "tool_result", "result"]
    assert rows[0]["content"]["text"] == "look around"
    assert rows[1]["content"]["name"] == "echo"
    assert "abc123secretvalue" not in str(rows) and "[REDACTED" in rows[1]["content"]["input"]["note"]
    assert len(rows[2]["content"]["text"]) <= MAX_TOOL_RESULT_CHARS + 50
    assert rows[2]["content"]["text"].endswith("[truncated]")
    assert rows[5]["content"]["text"] == "all done"


def test_unknown_run_404_and_known_run_empty(store, client):
    assert client.get("/api/agents/runs/nope/transcript").status_code == 404
    run = store.create_run("onboarding", "x", "manual")
    r = client.get(f"/api/agents/runs/{run.id}/transcript")
    assert r.status_code == 200 and r.json() == []


def test_sink_seq_gapless_per_run(db_url):
    a, b = PostgresTranscriptSink(db_url, "run-a"), PostgresTranscriptSink(db_url, "run-b")
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("DELETE FROM run_transcripts WHERE run_id IN ('run-a','run-b')")
    a.append("user", {"text": "1"}); b.append("user", {"text": "1"}); a.append("assistant", {"text": "2"})
    assert [r["seq"] for r in list_transcript(db_url, "run-a")] == [1, 2]
    assert [r["seq"] for r in list_transcript(db_url, "run-b")] == [1]


def test_sdk_runtime_records_stream(monkeypatch, registry):
    import claude_agent_sdk as sdk
    from constellation.agents.models import AgentDef

    msgs = [
        sdk.AssistantMessage(content=[sdk.TextBlock(text="thinking"),
                                      sdk.ToolUseBlock(id="t1", name="echo", input={"k": SECRET})], model="m"),
        sdk.UserMessage(content=[sdk.ToolResultBlock(tool_use_id="t1", content="y" * 5000, is_error=False)]),
        sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                          session_id="s", total_cost_usd=0.01, result="fin"),
    ]

    async def fake_query(*, prompt, options):
        for m in msgs:
            yield m

    monkeypatch.setattr(sdk, "query", fake_query)

    class ListSink:
        rows: list = []

        def append(self, role, content):
            self.rows.append((role, content))

    sink = ListSink(); sink.rows = []
    agent = AgentDef(id="agent:a", name="a", system_prompt="p", tools=["echo"])
    res = asyncio.run(ToolRegistrySDKRuntime(registry).run(agent, RunTask(instruction="go"), sink=sink))
    assert res.ok and res.output == "fin"
    assert [r for r, _ in sink.rows] == ["user", "assistant", "tool_use", "tool_result", "result"]
    assert sink.rows[2][1]["name"] == "echo" and sink.rows[3][1]["text"].endswith("[truncated]")
