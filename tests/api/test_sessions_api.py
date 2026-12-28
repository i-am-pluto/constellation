"""Sessions API: start, list, read, stream (SSE), answer, resume; onboarding is non-blocking."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from constellation.api.app import create_app
from constellation.agent.run import dependencies as agent_dependencies
from constellation.workflows.onboarding import dependencies as onboarding_dependencies
from constellation.workflows.sessions import event_stream
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.models import Node, NodeType
from constellation.workflows.tools.scripted import ScriptedRuntime
from constellation.workflows.questions.models import QuestionStatus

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


def uname(prefix="sess"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class FakeRunner:
    """A SessionRunner that finishes at once, leaving one open question behind."""

    def __init__(self, graph, questions, jobs, events, *, ask=True):
        self.graph, self.questions, self.jobs, self.events = graph, questions, jobs, events
        self.ask = ask
        self.resumed: list[str] = []

    async def run(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        app_id = job.subject_id
        self.jobs.set_status(job_id, "running")
        self.events.append(job_id, "layer", {"name": "layer1_scan", "status": "running", "counts": {}})
        self.events.append(job_id, "layer", {"name": "layer1_scan", "status": "succeeded",
                                             "counts": {"files": 3}})
        self.events.append(job_id, "message", {"role": "agent", "text": "Found a CODEOWNERS file."})
        self.graph.upsert_node(Node(id="party:team-pay", type=NodeType.PARTY, name="team-pay",
                                    props={"kind": "team"}, confidence=0.5, source="model:claude:x"),
                               actor="model:claude:x")
        if self.ask:
            self.questions.add_question(
                scope=job_id, subject_id=app_id, group=f"{app_id}/session",
                text="Is team-pay the owner?",
                proposed={"edge": {"type": "owned_by", "src": app_id, "dst": "party:team-pay"}})
        self.events.append(job_id, "layer", {"name": "layer3_questions", "status": "succeeded", "counts": {}})
        self.jobs.set_status(job_id, "completed")

    async def resume(self, job_id: str) -> None:
        self.resumed.append(job_id)
        self.events.append(job_id, "message", {"role": "agent", "text": "Resuming layer 2."})
        self.jobs.set_status(job_id, "completed")


@pytest.fixture
def env(db_url, tmp_path, monkeypatch):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute(TRUNCATE)
    root = tmp_path / "repos"
    root.mkdir()
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(root))
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "http://constellation.test")
    agent_dependencies._default_store = None
    app = create_app()
    app.state.harness_runtime = ScriptedRuntime(app.state.run_tokens, app.state.tool_services, scripts=[])
    state = SimpleNamespace(app=app, root=root, graph=app.state.graph_service, events=app.state.event_log,
                            jobs=app.state.jobs, questions=app.state.questions, db_url=db_url)
    state.runner = FakeRunner(state.graph, state.questions, state.jobs, state.events)
    app.dependency_overrides[onboarding_dependencies.get_session_runner] = lambda: state.runner
    with TestClient(app) as client:
        state.client = client
        yield state


def make_repo(env, name=None):
    name = name or uname("repo")
    (env.root / name).mkdir()
    return name, str(env.root / name)


def start(env, **kw):
    name, path = make_repo(env)
    r = env.client.post("/api/sessions", json={"name": name, "path": path, **kw})
    assert r.status_code == 202, r.text
    return r.json()


def wait_for(fn, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")


def wait_completed(env, job_id):
    wait_for(lambda: env.jobs.get(job_id).status == "completed")
    return env.client.get(f"/api/sessions/{job_id}").json()


def read_sse(client, url, headers=None):
    """Parse a finished SSE response into frames: dicts with id/event/data, and the heartbeat count."""
    frames, hb, cur = [], 0, {}
    with client.stream("GET", url, headers=headers or {}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line == ": hb":
                hb += 1
            elif line == "":
                if cur:
                    frames.append(cur)
                    cur = {}
            else:
                k, _, v = line.partition(": ")
                cur[k] = json.loads(v) if k == "data" else v
    return frames, hb


def answer_body(job_id, n=1, **kw):
    return {"question_id": f"ask:{job_id}:{n}", "action": "accept", "answered_by": "alice", **kw}


def add_question(env, job, *, proposed=None, text="Who is on call?", n=None):
    return env.questions.add_question(scope=job.id, subject_id=job.subject_id or "application:x",
                                      group=f"{job.subject_id or 'application:x'}/session",
                                      text=text, proposed=proposed)


# ---------------------------------------------------------------- start validation
def test_start_rejects_paths_outside_root(env, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    name, inside = make_repo(env)
    (env.root / "escape").symlink_to(outside)
    for bad in (inside + "/../..", "/etc", str(outside), str(env.root / "escape"), str(env.root / "escape" / ".")):
        r = env.client.post("/api/sessions", json={"name": uname(), "path": bad})
        assert r.status_code == 422, bad
        assert r.json()["detail"]["code"] == "path_outside_repos", bad
    r = env.client.post("/api/sessions", json={"name": uname(), "path": str(env.root / "missing")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "path_not_directory"
    assert env.client.post("/api/sessions", json={"name": "", "path": inside}).status_code == 422
    assert env.client.post("/api/sessions", json={"name": uname()}).status_code == 422


def test_onboard_alias_applies_same_root_check_and_question_is_non_blocking(env, tmp_path):
    assert env.client.post("/api/onboard", json={"name": uname(), "path": str(tmp_path)}).status_code == 422
    name, path = make_repo(env)
    r = env.client.post("/api/onboard", json={"name": name, "path": path})
    assert r.status_code == 202 and set(r.json()) == {"job_id", "application_id", "repository_id"}
    job_id, app_id = r.json()["job_id"], r.json()["application_id"]
    view = wait_completed(env, job_id)
    assert view["status"] == "completed" and [s["name"] for s in view["steps"]][0] == "layer1_scan"
    assert [q["id"] for q in view["questions"]] == [f"ask:{job_id}:1"]
    assert env.client.get("/api/jobs/nope").status_code == 404

    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id, n=1))
    assert r.status_code == 200 and r.json()["status"] == "answered"
    edge = env.graph.get_edge(f"owned_by:{app_id}>party:team-pay")
    assert edge.locked and edge.confidence == 1.0 and edge.source == "user:alice"
    assert env.client.get(f"/api/sessions/{job_id}").json()["questions"] == []


# ---------------------------------------------------------------- full flow
def test_completed_session_events_are_gapless_and_include_answer(env):
    s = start(env, private_sources=["slack"])
    job_id, app_id = s["job_id"], s["application_id"]
    assert env.jobs.get(job_id).params["private_sources"] == ["slack"]
    view = wait_completed(env, job_id)
    assert view["last_seq"] >= 5
    q = view["questions"][0]
    assert q["id"] == f"ask:{job_id}:1" and q["group"] == f"{app_id}/session" and q["status"] == "open"

    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "answered"
    edge = env.graph.get_edge(f"owned_by:{app_id}>party:team-pay")
    assert edge.locked and edge.confidence == 1.0 and edge.source == "user:alice"

    frames, _ = read_sse(env.client, f"/api/sessions/{job_id}/events")
    seqs = [int(f["id"]) for f in frames if "id" in f]
    assert seqs == list(range(1, len(seqs) + 1))  # gapless from 1
    types = [f["event"] for f in frames]
    assert types[-1] == "end" and "answer" in types and "question" not in types
    assert all(f["data"]["seq"] == int(f["id"]) and f["data"]["type"] == f["event"]
               for f in frames if "id" in f)
    states = [f["data"]["payload"]["status"] for f in frames if f["event"] == "state"]
    assert states == ["running", "completed"]
    answer = next(f for f in frames if f["event"] == "answer")
    assert answer["data"]["payload"] == {"question_id": q["id"], "action": "accept", "value": None}


def finished_job(env):
    s = start(env)
    job_id = s["job_id"]
    wait_completed(env, job_id)
    assert env.client.post(f"/api/sessions/{job_id}/answer",
                           json=answer_body(job_id, action="reject")).status_code == 200
    return s


def test_reconnect_replays_only_after_last_event_id_and_clients_match(env):
    job_id = finished_job(env)["job_id"]
    url = f"/api/sessions/{job_id}/events"
    full, _ = read_sse(env.client, url)
    again, _ = read_sse(TestClient(env.app), url)
    assert full == again  # two clients, identical streams
    assert [f["id"] for f in full if "id" in f][:3] == ["1", "2", "3"]

    tail, _ = read_sse(env.client, url, headers={"Last-Event-ID": "3"})
    assert [int(f["id"]) for f in tail if "id" in f] == [
        int(f["id"]) for f in full if "id" in f and int(f["id"]) > 3]
    assert tail[-1]["event"] == "end"
    via_query, _ = read_sse(env.client, url + "?after=3")
    assert via_query == tail
    beyond, _ = read_sse(env.client, url + "?after=999")
    assert [f["event"] for f in beyond] == ["end"]


def test_unknown_session_is_404_before_streaming(env):
    for method, url in (("get", "/api/sessions/nope"), ("get", "/api/sessions/nope/events"),
                        ("post", "/api/sessions/nope/resume")):
        r = getattr(env.client, method)(url)
        assert r.status_code == 404 and r.json()["detail"]["code"] == "session_not_found"
    r = env.client.post("/api/sessions/nope/answer", json={"question_id": "ask:nope:1", "action": "accept"})
    assert r.status_code == 404


def test_heartbeat_comment_while_running(env, monkeypatch):
    monkeypatch.setattr(event_stream, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(event_stream, "POLL_SECONDS", 0.02)
    job = env.jobs.create(kind="onboard", subject_id="application:hb", params={})
    env.jobs.set_status(job.id, "running")
    threading.Timer(0.4, lambda: env.jobs.set_status(job.id, "completed")).start()
    frames, hb = read_sse(env.client, f"/api/sessions/{job.id}/events")
    assert hb >= 2
    assert [f["event"] for f in frames] == ["state", "state", "end"]  # running, completed, end


def test_disconnect_stops_generator(env, monkeypatch):
    monkeypatch.setattr(event_stream, "POLL_SECONDS", 0.01)
    job = env.jobs.create(kind="onboard", subject_id="application:dc", params={})
    env.jobs.set_status(job.id, "running")

    class Req:
        calls = 0

        async def is_disconnected(self):
            Req.calls += 1
            return Req.calls > 3

    async def drain():
        return [x async for x in event_stream.stream_events(Req(), env.jobs, env.events, job.id, 0)]

    out = asyncio.run(asyncio.wait_for(drain(), timeout=5))
    assert len(out) == 1 and "event: state" in out[0] and Req.calls == 4  # the running event, then it stopped


# ---------------------------------------------------------------- answers
def test_answer_errors(env):
    job_id = finished_job(env)["job_id"]
    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "question_closed"
    assert env.client.post(f"/api/sessions/{job_id}/answer",
                           json=answer_body(job_id, action="maybe")).status_code == 422
    assert env.client.post(f"/api/sessions/{job_id}/answer",
                           json=answer_body(job_id, n=9)).status_code == 404
    assert env.client.post(f"/api/sessions/{job_id}/answer", json={"action": "accept"}).status_code == 422
    other = finished_job(env)["job_id"]
    assert env.client.post(f"/api/sessions/{job_id}/answer",
                           json=answer_body(other)).status_code == 404  # question of another session
    job = env.jobs.create(kind="onboard", subject_id="application:ft", params={})
    q = add_question(env, job)
    r = env.client.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": q.id, "action": "edit", "answered_by": "alice"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_answer"


def test_answer_after_interrupt_is_stored_applied_and_logged(env):
    job = env.jobs.create(kind="onboard", subject_id="application:int", params={})
    env.jobs.set_status(job.id, "running")
    env.jobs.set_status(job.id, "interrupted")
    env.graph.upsert_node(Node(id="application:int", type=NodeType.APPLICATION, name="int",
                               confidence=1.0, source="user:local"), actor="user:local")
    env.graph.upsert_node(Node(id="party:team-pay", type=NodeType.PARTY, name="team-pay",
                               props={"kind": "team"}, confidence=1.0, source="user:local"),
                          actor="user:local")
    q = add_question(env, job, text="Is this the owner?", proposed={
        "edge": {"type": "owned_by", "src": "application:int", "dst": "party:team-pay"}})
    new_value = {"edge": {"type": "owned_by", "src": "application:int", "dst": "party:team-pay",
                          "props": {"via": "user"}}}
    r = env.client.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": q.id, "action": "edit", "value": new_value, "answered_by": "alice"})
    assert r.status_code == 200 and r.json()["status"] == "answered"
    edge = env.graph.get_edge("owned_by:application:int>party:team-pay")
    assert edge.source == "user:alice" and edge.locked and edge.props == {"via": "user"}
    last = env.events.list_after(job.id, 0)[-1]
    assert last.type.value == "answer" and last.payload["action"] == "edit" and last.payload["value"] == new_value
    assert env.jobs.get(job.id).status == "interrupted"


def test_free_text_and_privacy_grant_answers(env):
    job = env.jobs.create(kind="onboard", subject_id="application:qa", params={})
    q = add_question(env, job, text="Who is on call?", proposed={})
    r = env.client.post(f"/api/sessions/{job.id}/answer", json=answer_body(job.id, n=1, value="the platform team"))
    assert r.status_code == 200 and r.json()["status"] == "answered"
    assert env.client.post(f"/api/sessions/{job.id}/answer",
                           json=answer_body(job.id, n=1, value="again")).status_code == 409
    with psycopg.connect(env.db_url) as c:
        row = c.execute("SELECT value FROM answers WHERE question_id=%s", (q.id,)).fetchone()
    assert row[0] == "the platform team"

    with psycopg.connect(env.db_url, autocommit=True) as c:
        c.execute(
            "INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
            " VALUES ('grant:slack','privacy','slack','May agents read conversations in Slack?',%s,0)",
            (Jsonb({"grant": "slack"}),))
    r = env.client.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": "grant:slack", "action": "accept", "answered_by": "alice"})
    assert r.status_code == 200 and r.json()["status"] == "answered"
    assert "slack" in env.graph.get_node("party:user").props["private_source_grants"]
    assert env.questions.get("grant:slack").status == QuestionStatus.ANSWERED


# ---------------------------------------------------------------- list / resume
def test_list_filters_and_orders_newest_first(env):
    a, b = start(env), start(env)
    wait_completed(env, a["job_id"])
    wait_completed(env, b["job_id"])
    ids = [j["id"] for j in env.client.get("/api/sessions").json()]
    assert ids.index(b["job_id"]) < ids.index(a["job_id"])
    only = env.client.get("/api/sessions", params={"application_id": a["application_id"]}).json()
    assert [j["id"] for j in only] == [a["job_id"]] and only[0]["questions"] and only[0]["last_seq"] >= 1


def test_resume_only_from_interrupted(env):
    job_id = finished_job(env)["job_id"]
    r = env.client.post(f"/api/sessions/{job_id}/resume")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_resumable"

    job = env.jobs.create(kind="onboard", subject_id="application:rs", params={})
    env.jobs.set_status(job.id, "running")
    env.jobs.set_status(job.id, "interrupted")
    r = env.client.post(f"/api/sessions/{job.id}/resume")
    assert r.status_code == 202 and r.json() == {"job_id": job.id}
    wait_for(lambda: env.jobs.get(job.id).status == "completed")
    assert env.runner.resumed == [job.id]
    assert env.client.post(f"/api/sessions/{job.id}/resume").status_code == 409


# ---------------------------------------------------------------- question proposals
def open_node_question(env, node_id, proposed_node):
    job = env.jobs.create(kind="onboard", subject_id="application:nn", params={})
    add_question(env, job, text="Is this a document?",
                 proposed={"node": proposed_node})
    return job


def test_accept_nameless_proposed_node_becomes_locked_user_fact(env):
    nid = f"document:{uname('purpose')}"
    job = open_node_question(env, nid, {"id": nid, "type": "document"})
    q = env.questions.list_questions(status=QuestionStatus.OPEN)[0]
    r = env.client.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": q.id, "action": "accept", "answered_by": "alice"})
    assert r.status_code == 200 and r.json()["status"] == "answered"
    node = env.graph.get_node(nid)
    assert node.locked and node.source == "user:alice" and node.confidence == 1.0 and node.name


def test_edit_and_reject_nameless_proposed_node_still_work(env):
    nid = f"document:{uname('edit')}"
    job = open_node_question(env, nid, {"id": nid, "type": "document"})
    q = env.questions.list_questions(status=QuestionStatus.OPEN)[0]
    r = env.client.post(f"/api/sessions/{job.id}/answer", json={
        "question_id": q.id, "action": "edit", "answered_by": "alice",
        "value": {"node": {"id": nid, "type": "document", "name": "Purpose"}}})
    assert r.status_code == 200 and env.graph.get_node(nid).name == "Purpose" and env.graph.get_node(nid).locked

    rid = f"document:{uname('rej')}"
    job2 = open_node_question(env, rid, {"id": rid, "type": "document"})
    q2 = env.questions.list_questions(status=QuestionStatus.OPEN)[0]
    r = env.client.post(f"/api/sessions/{job2.id}/answer",
                        json={"question_id": q2.id, "action": "reject", "answered_by": "alice"})
    assert r.status_code == 200 and r.json()["status"] == "dismissed" and env.graph.get_node(rid) is None


def test_malformed_proposed_node_value_is_still_422(env):
    nid = f"document:{uname('bad')}"
    job = open_node_question(env, nid, {"id": nid, "type": "document"})
    q = env.questions.list_questions(status=QuestionStatus.OPEN)[0]
    r = env.client.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": q.id, "action": "edit", "value": "oops", "answered_by": "alice"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_answer"
