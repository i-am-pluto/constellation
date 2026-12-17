"""T120: chat API. Real Postgres (private database constellation_t120), fake runtimes, no model calls."""

import asyncio
import os
import time

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.agents.store import AgentStore
from constellation.api.routers import chat as chat_router
from constellation.api.routers import onboarding as onboarding_router
from constellation.api.routers import sessions as sessions_router
from constellation.graph.migrate import run_migrations
from constellation.graph.models import Node, NodeType
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore
from constellation.harness.base import RunResult
from constellation.harness.chat.runner import ChatRunner
from constellation.harness.model_access import ModelAccess, model_access
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.onboarding.tools import onboarding_registry
from constellation.sessions.broker import SessionBroker
from constellation.sessions.store import PostgresEventLog

ADMIN = os.environ.get("CHAT_TEST_ADMIN_URL", "postgresql://postgres:constellation_test@127.0.0.1:55442/postgres")
DB_URL = os.environ.get("CHAT_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_t120")
OK = ModelAccess(True, "anthropic", message="model access: test")


@pytest.fixture(scope="module")
def db_url():
    try:
        with psycopg.connect(ADMIN, autocommit=True) as c:
            if not c.execute("SELECT 1 FROM pg_database WHERE datname='constellation_t120'").fetchone():
                c.execute("CREATE DATABASE constellation_t120")
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.fail(f"test Postgres not reachable: {e}")
    return DB_URL


class Scripted:
    """Runtime double. `hold` (threading.Event) blocks the run; `ask` makes it call ask_user first."""

    def __init__(self, registry=None, output="Done.", hold=None, ask=None):
        self.registry, self.output, self.hold, self.ask, self.tasks = registry, output, hold, ask, []

    async def run(self, agent_def, task, *, tools=(), skills=(), sink=None):
        self.tasks.append(task)
        while self.hold is not None and not self.hold.is_set():
            await asyncio.sleep(0.02)
        out = self.output
        if self.ask:
            res = await self.registry.acall("ask_user", self.ask)
            out = f"{out} {res['result']['answer']['value']}"
        return RunResult(ok=True, output=out, turns=1)


def make_env(db_url, access=OK, **scripted):
    graph = GraphService(PostgresGraphStore(db_url))
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events=events)
    broker = SessionBroker()
    holder = {}

    def factory(session):
        rt = Scripted(onboarding_registry(graph, session=session, model_id="claude"), **scripted)
        holder["rt"] = rt
        return rt

    runner = ChatRunner(graph=graph, agents=AgentStore(db_url), jobs=jobs, events=events, broker=broker,
                        runtime_factory=factory, access=lambda: access)
    app = FastAPI()
    for r in (onboarding_router.router, sessions_router.router, chat_router.router):
        app.include_router(r)
    app.state.session_broker = broker
    app.dependency_overrides[onboarding_router.get_graph_service] = lambda: graph
    app.dependency_overrides[chat_router.get_chat_runner] = lambda: runner
    app.dependency_overrides[onboarding_router.get_session_runner] = lambda: None  # resume of a chat never runs it
    return app, type("Env", (), {"graph": graph, "events": events, "jobs": jobs, "broker": broker,
                                 "holder": holder, "db_url": db_url})


@pytest.fixture
def env(db_url):
    app, e = make_env(db_url)
    with TestClient(app) as client:
        e.client, e.app = client, app
        yield e


def wait_for(fn, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if v := fn():
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def dialogue(env, chat_id):
    return [(e.type.value, e.payload) for e in env.events.list_after(chat_id) if e.type.value != "state"]


def test_create_list_get(env):
    r = env.client.post("/api/chat", json={"title": "Billing questions"})
    assert r.status_code == 201
    c = r.json()
    assert c["status"] == "idle" and c["title"] == "Billing questions" and c["steps"] == []
    assert c["kind"] == "chat" and c["open_questions"] == [] and c["application_id"] is None
    assert env.client.post("/api/chat", json={}).json()["title"] == "New chat"
    listing = env.client.get("/api/chat").json()
    assert listing[0]["id"] != c["id"] or len(listing) >= 2  # newest first
    mine = next(x for x in listing if x["id"] == c["id"])
    assert mine["title"] == "Billing questions" and mine["status"] == "idle" and mine["last_message"] is None
    assert env.client.get(f"/api/chat/{c['id']}").json()["id"] == c["id"]
    for bad in (env.client.get("/api/chat/nope"), env.client.post("/api/chat/nope/messages", json={"text": "x"})):
        assert bad.status_code == 404 and bad.json()["error"]["code"] == "chat_not_found"


def test_create_with_application(env):
    env.graph.upsert_node(Node(id="application:chat-demo", type=NodeType.APPLICATION, name="chat-demo",
                               confidence=1.0, source="user:alice"), actor="user:alice")
    c = env.client.post("/api/chat", json={"application_id": "application:chat-demo"}).json()
    assert c["application_id"] == "application:chat-demo"
    r = env.client.post("/api/chat", json={"application_id": "application:missing"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "application_not_found"


def test_chat_ids_not_mixed_with_other_jobs(env):
    job = env.jobs.create(kind="onboard", subject_id=None, params={})
    assert env.client.get(f"/api/chat/{job.id}").status_code == 404
    assert job.id not in [c["id"] for c in env.client.get("/api/chat").json()]


def test_send_message_runs_turn_and_returns_to_idle(env):
    cid = env.client.post("/api/chat", json={}).json()["id"]
    r = env.client.post(f"/api/chat/{cid}/messages", json={"text": "  what apps exist?  "})
    assert r.status_code == 202 and r.json() == {"turn": 1}
    wait_for(lambda: env.jobs.get(cid).status == "idle" and env.events.last_seq(cid) >= 6)
    assert dialogue(env, cid) == [("user_message", {"text": "what apps exist?"}), ("turn", {"state": "start", "n": 1}),
                                  ("message", {"role": "agent", "text": "Done."}), ("turn", {"state": "end", "n": 1})]
    assert [e.payload["status"] for e in env.events.list_after(cid) if e.type.value == "state"] == ["running", "idle"]
    assert env.holder["rt"].tasks[0].instruction == "what apps exist?"
    assert env.client.post(f"/api/chat/{cid}/messages", json={"text": "again"}).json() == {"turn": 2}
    wait_for(lambda: env.jobs.get(cid).status == "idle" and env.events.last_seq(cid) >= 12)
    view = env.client.get(f"/api/chat/{cid}").json()
    assert view["status"] == "idle" and view["last_seq"] == env.events.last_seq(cid)
    assert env.client.get("/api/chat").json()[0]["last_message"] == "Done."


def test_empty_message_rejected(env):
    cid = env.client.post("/api/chat", json={}).json()["id"]
    for text in ("", "   \n"):
        r = env.client.post(f"/api/chat/{cid}/messages", json={"text": text})
        assert r.status_code == 422 and r.json()["error"]["code"] == "empty_message"
    assert env.events.last_seq(cid) == 0 and env.jobs.get(cid).status == "idle"


def test_second_message_during_turn_is_409(db_url):
    import threading

    hold = threading.Event()
    app, e = make_env(db_url, hold=hold)
    with TestClient(app) as client:
        cid = client.post("/api/chat", json={}).json()["id"]
        assert client.post(f"/api/chat/{cid}/messages", json={"text": "one"}).status_code == 202
        r = client.post(f"/api/chat/{cid}/messages", json={"text": "two"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "turn_in_progress"
        assert [p["text"] for t, p in dialogue(e, cid) if t == "user_message"] == ["one"]
        hold.set()
        wait_for(lambda: e.jobs.get(cid).status == "idle")
        assert client.post(f"/api/chat/{cid}/messages", json={"text": "three"}).status_code == 202


def test_no_model_access_is_a_plain_message_and_chat_stays_idle(db_url):
    app, e = make_env(db_url, access=model_access({}))
    with TestClient(app) as client:
        cid = client.post("/api/chat", json={}).json()["id"]
        r = client.post(f"/api/chat/{cid}/messages", json={"text": "hello"})
        assert r.status_code == 202
        wait_for(lambda: e.events.last_seq(cid) >= 5 and e.jobs.get(cid).status == "idle")
        d = dialogue(e, cid)
        assert [t for t, _ in d] == ["user_message", "turn", "message", "turn"]
        assert "ANTHROPIC_API_KEY" in d[2][1]["text"]
        assert client.get(f"/api/chat/{cid}").json()["status"] == "idle"


def test_answer_resumes_waiting_tool_call(db_url):
    app, e = make_env(db_url, ask={"kind": "free_text", "text": "Which team owns billing?"}, output="Owner:")
    with TestClient(app) as client:
        cid = client.post("/api/chat", json={}).json()["id"]
        client.post(f"/api/chat/{cid}/messages", json={"text": "who owns billing?"})
        view = wait_for(lambda: (v := client.get(f"/api/chat/{cid}").json())["status"] == "waiting_for_user" and v)
        assert [q["id"] for q in view["open_questions"]] == [f"ask:{cid}:1"]
        r = client.post(f"/api/chat/{cid}/answer", json={"question_id": f"ask:{cid}:1", "action": "accept",
                                                          "value": "payments", "answered_by": "alice"})
        assert r.status_code == 200, r.text
        wait_for(lambda: e.jobs.get(cid).status == "idle" and e.events.list_after(cid)[-1].payload == {"status": "idle"})
        states = [p["status"] for t, p in [(x.type.value, x.payload) for x in e.events.list_after(cid)] if t == "state"]
        assert states == ["running", "waiting_for_user", "running", "idle"]
        d = dialogue(e, cid)
        assert [t for t, _ in d] == ["user_message", "turn", "question", "answer", "message", "turn"], d
        assert d[4][1]["text"] == "Owner: payments", d[4]
        assert client.get(f"/api/chat/{cid}").json()["open_questions"] == []


def test_events_route_for_chat_ids_and_sse_never_ends(env, monkeypatch):
    monkeypatch.setattr(sessions_router, "HEARTBEAT_SECONDS", 0.1)
    monkeypatch.setattr(sessions_router, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(sessions_router, "END_GRACE_SECONDS", 0.1)
    cid = env.client.post("/api/chat", json={}).json()["id"]
    env.client.post(f"/api/chat/{cid}/messages", json={"text": "hi"})
    wait_for(lambda: env.jobs.get(cid).status == "idle" and env.events.last_seq(cid) >= 6)
    env.jobs.set_status(cid, "interrupted")  # an onboarding job in this state would get `end`
    for url in (f"/api/chat/{cid}/events", f"/api/sessions/{cid}/events"):
        lines, hb = [], 0
        with env.client.stream("GET", url) as r:
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
            for line in r.iter_lines():
                lines.append(line)
                hb += line == ": hb"
                if hb >= 3:
                    break
        events = [l.split(": ", 1)[1] for l in lines if l.startswith("event: ")]
        assert events[:4] == ["state", "user_message", "turn", "message"] and "end" not in events
    assert env.client.get("/api/sessions/nope/events").status_code == 404


def test_resume_accepts_chat_ids(env):
    cid = env.client.post("/api/chat", json={}).json()["id"]
    env.jobs.set_status(cid, "interrupted")
    assert env.client.post(f"/api/sessions/{cid}/resume").status_code == 202
    assert env.jobs.get(cid).status == "idle"
    assert env.client.post(f"/api/sessions/{cid}/resume").status_code == 202
