"""Sessions API (T99): start, read, SSE, answer, resume. Real Postgres; the orchestrator is a fake runner."""

import asyncio
import json
import os
import threading
import time
import uuid

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from constellation.api.routers import onboarding as onboarding_router
from constellation.api.routers import sessions as sessions_router
from constellation.graph.migrate import run_migrations
from constellation.graph.models import Node, NodeType
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore
from constellation.harness.onboarding.ask import AskUser
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.privacy import GraphGrantStore, PrivacyGate
from constellation.questions.service import QuestionService
from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import AskAnswer
from constellation.sessions.store import PostgresEventLog

DB_URL = os.environ.get(
    "SESSIONS_API_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


def uname(prefix="sess"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class FakeRunner:
    """Stands in for the orchestrator and for T97's ask_user: same persisted order (question row and event
    first, then waiting_for_user, then await the broker)."""

    def __init__(self, db_url, events, jobs, broker, graph):
        self.db_url, self.events, self.jobs, self.broker, self.graph = db_url, events, jobs, broker, graph
        self.gate = PrivacyGate(GraphGrantStore(graph))
        self.resumed: list[str] = []
        self.answers: list[AskAnswer] = []

    async def ask(self, job_id, n, kind, text, proposed, subject_id):
        """The real AskUser tool (T97); `n` is unused, it numbers the questions itself."""
        out = await AskUser(self.broker, self.events, self.jobs, QuestionService(self.graph), self.gate,
                            job_id)({"kind": kind, "text": text, "proposed": proposed, "target_id": subject_id})
        ans = AskAnswer(question_id=out["question_id"], **out["answer"])
        self.answers.append(ans)
        return ans

    async def run(self, job_id):
        job = self.jobs.get(job_id)
        app_id = job.subject_id
        self.jobs.set_status(job_id, "running")
        self.events.append(job_id, "layer", {"name": "layer1_scan", "status": "succeeded", "counts": {"files": 3}})
        self.events.append(job_id, "message", {"role": "agent", "text": "Found a CODEOWNERS file."})
        self.graph.upsert_node(Node(id="party:team-pay", type=NodeType.PARTY, name="team-pay",
                                    props={"kind": "team"}, confidence=0.5, source="model:claude:x"),
                               actor="model:claude:x")
        proposed = {"edge": {"type": "owned_by", "src": app_id, "dst": "party:team-pay"}}
        await self.ask(job_id, 1, "confirm_fact", "Is team-pay the owner?", proposed, None)
        self.events.append(job_id, "layer", {"name": "layer3_questions", "status": "succeeded", "counts": {}})
        self.jobs.set_status(job_id, "completed")

    async def resume(self, job_id):
        self.resumed.append(job_id)
        self.events.append(job_id, "message", {"role": "agent", "text": "Resuming layer 2."})
        self.jobs.set_status(job_id, "completed")


@pytest.fixture
def env(db_url, tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(root))
    graph = GraphService(PostgresGraphStore(db_url))
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events=events)
    broker = SessionBroker()
    runner = FakeRunner(db_url, events, jobs, broker, graph)
    app = FastAPI()
    app.include_router(onboarding_router.router)
    app.include_router(sessions_router.router)
    app.state.session_broker = broker
    app.dependency_overrides[onboarding_router.get_graph_service] = lambda: graph
    app.dependency_overrides[onboarding_router.get_session_runner] = lambda: runner
    with TestClient(app) as client:
        yield type("Env", (), {"app": app, "client": client, "root": root, "graph": graph, "events": events,
                               "jobs": jobs, "broker": broker, "runner": runner, "db_url": db_url})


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
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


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


def test_onboard_alias_applies_same_root_check(env, tmp_path):
    assert env.client.post("/api/onboard", json={"name": uname(), "path": str(tmp_path)}).status_code == 422
    name, path = make_repo(env)
    r = env.client.post("/api/onboard", json={"name": name, "path": path})
    assert r.status_code == 202 and set(r.json()) == {"job_id", "application_id", "repository_id"}
    wait_for(lambda: env.jobs.get(r.json()["job_id"]).status == "waiting_for_user")
    j = env.client.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert j["status"] == "waiting_for_user" and [s["name"] for s in j["steps"]][0] == "layer1_scan"
    assert env.client.get("/api/jobs/nope").status_code == 404
    env.broker.resolve(f"ask:{r.json()['job_id']}:1", AskAnswer(question_id=f"ask:{r.json()['job_id']}:1",
                                                                  action="reject"))
    wait_for(lambda: env.jobs.get(r.json()["job_id"]).status == "completed")


# ---------------------------------------------------------------- full flow
def test_full_flow_start_stream_question_answer_completed(env):
    s = start(env, private_sources=["slack"])
    job_id, app_id = s["job_id"], s["application_id"]
    assert env.jobs.get(job_id).params["private_sources"] == ["slack"]

    collected = {}

    def stream_in_thread():  # a separate client: its stream ends only when the job reaches an end state
        collected["frames"], collected["hb"] = read_sse(TestClient(env.app), f"/api/sessions/{job_id}/events")

    t = threading.Thread(target=stream_in_thread)
    t.start()
    view = wait_for(lambda: (v := env.client.get(f"/api/sessions/{job_id}").json())["questions"] and v)
    assert view["status"] == "waiting_for_user" and view["last_seq"] >= 5
    q = view["questions"][0]
    assert q["id"] == f"ask:{job_id}:1" and q["group"] == f"{app_id}/session" and q["status"] == "open"

    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "answered"
    t.join(timeout=15)
    assert not t.is_alive()

    frames = collected["frames"]
    seqs = [int(f["id"]) for f in frames if "id" in f]
    assert seqs == list(range(1, len(seqs) + 1))  # gapless from 1
    types = [f["event"] for f in frames]
    assert types[-1] == "end" and "question" in types and "answer" in types
    assert types.index("question") < types.index("answer")
    last_state = [f for f in frames if f["event"] == "state"][-1]
    assert last_state["data"]["payload"] == {"status": "completed"}
    assert all(f["data"]["seq"] == int(f["id"]) and f["data"]["type"] == f["event"] for f in frames if "id" in f)

    assert env.jobs.get(job_id).status == "completed"
    edge = env.graph.get_edge(f"owned_by:{app_id}>party:team-pay")
    assert edge.locked and edge.confidence == 1.0 and edge.source == "user:alice"
    assert env.client.get(f"/api/sessions/{job_id}").json()["questions"] == []


def finished_job(env):
    s = start(env)
    job_id = s["job_id"]
    wait_for(lambda: env.jobs.get(job_id).status == "waiting_for_user")
    assert env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id, action="reject")).status_code == 200
    wait_for(lambda: env.jobs.get(job_id).status == "completed")
    return s


def test_reconnect_replays_only_after_last_event_id_and_clients_match(env):
    job_id = finished_job(env)["job_id"]
    url = f"/api/sessions/{job_id}/events"
    full, _ = read_sse(env.client, url)
    again, _ = read_sse(TestClient(env.app), url)
    assert full == again  # two clients, identical streams
    assert [f["id"] for f in full if "id" in f][:3] == ["1", "2", "3"]

    tail, _ = read_sse(env.client, url, headers={"Last-Event-ID": "3"})
    assert [int(f["id"]) for f in tail if "id" in f] == [int(f["id"]) for f in full if "id" in f and int(f["id"]) > 3]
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


def test_heartbeat_comment_while_waiting(env, monkeypatch):
    monkeypatch.setattr(sessions_router, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(sessions_router, "POLL_SECONDS", 0.02)
    job = env.jobs.create(kind="onboard", subject_id="application:hb", params={})
    env.jobs.set_status(job.id, "running")
    env.jobs.set_status(job.id, "waiting_for_user")

    threading.Timer(0.4, lambda: env.jobs.set_status(job.id, "interrupted")).start()
    frames, hb = read_sse(env.client, f"/api/sessions/{job.id}/events")
    assert hb >= 2
    assert [f["event"] for f in frames] == ["state", "state", "state", "end"]  # running, waiting, interrupted


def test_disconnect_stops_generator(env, monkeypatch):
    monkeypatch.setattr(sessions_router, "POLL_SECONDS", 0.01)
    job = env.jobs.create(kind="onboard", subject_id="application:dc", params={})
    env.jobs.set_status(job.id, "running")

    class Req:
        calls = 0

        async def is_disconnected(self):
            Req.calls += 1
            return Req.calls > 3

    async def drain():
        return [x async for x in sessions_router.stream_events(Req(), env.jobs, env.events, job.id, 0)]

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
    other = finished_job(env)["job_id"]
    assert env.client.post(f"/api/sessions/{job_id}/answer",
                           json=answer_body(other)).status_code == 404  # question of another session


def test_answer_after_interrupt_is_stored_applied_and_logged(env):
    s = start(env)
    job_id, app_id = s["job_id"], s["application_id"]
    wait_for(lambda: env.jobs.get(job_id).status == "waiting_for_user")
    for task in list(env.app.state.session_tasks):  # simulate a restart: the waiter is gone
        env.app.state.session_tasks.discard(task)
    env.broker._futures.clear()
    env.jobs.sweep_interrupted()
    assert env.jobs.get(job_id).status == "interrupted"

    new_value = {"edge": {"type": "owned_by", "src": app_id, "dst": "party:team-pay", "props": {"via": "user"}}}
    r = env.client.post(f"/api/sessions/{job_id}/answer",
                        json=answer_body(job_id, action="edit", value=new_value))
    assert r.status_code == 200 and r.json()["status"] == "answered"
    edge = env.graph.get_edge(f"owned_by:{app_id}>party:team-pay")
    assert edge.source == "user:alice" and edge.locked and edge.props == {"via": "user"}
    last = env.events.list_after(job_id, 0)[-1]
    assert last.type.value == "answer" and last.payload["action"] == "edit" and last.payload["value"] == new_value
    assert env.jobs.get(job_id).status == "interrupted"


def test_free_text_and_privacy_grant_answers(env):
    job = env.jobs.create(kind="onboard", subject_id="application:qa", params={})
    env.jobs.set_status(job.id, "running")

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    try:
        f1 = asyncio.run_coroutine_threadsafe(
            env.runner.ask(job.id, 1, "free_text", "Who is on call?", {}, "application:qa"), loop)
        wait_for(lambda: env.broker.pending(job.id) == [f"ask:{job.id}:1"])
        r = env.client.post(f"/api/sessions/{job.id}/answer",
                            json=answer_body(job.id, n=1, value="the platform team"))
        assert r.status_code == 200  # a live ask_user applies free_text itself, a moment later
        assert f1.result(5).value == "the platform team"
        assert QuestionService(env.graph).get(f"ask:{job.id}:1").status.value == "answered"
        assert env.client.post(f"/api/sessions/{job.id}/answer",
                               json=answer_body(job.id, n=1, value="again")).status_code == 409

        f2 = asyncio.run_coroutine_threadsafe(
            env.runner.ask(job.id, 2, "privacy_grant", "May I read chat?", {"source": "chat"}, "application:qa"),
            loop)
        wait_for(lambda: env.broker.pending(job.id) == [f"ask:{job.id}:2"])
        assert env.client.post(f"/api/sessions/{job.id}/answer",
                               json=answer_body(job.id, n=2, action="edit")).status_code == 422
        r = env.client.post(f"/api/sessions/{job.id}/answer", json=answer_body(job.id, n=2))
        assert r.status_code == 200 and f2.result(5).action == "accept"
        assert "chat" in env.graph.get_node("party:user").props["private_source_grants"]
    finally:
        loop.call_soon_threadsafe(loop.stop)
    with psycopg.connect(env.db_url) as c:
        row = c.execute("SELECT value FROM answers WHERE question_id=%s", (f"ask:{job.id}:1",)).fetchone()
    assert row[0] == "the platform team"


# ---------------------------------------------------------------- list / resume
def test_list_filters_and_orders_newest_first(env):
    a, b = start(env), start(env)
    wait_for(lambda: env.jobs.get(b["job_id"]).status == "waiting_for_user")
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


def test_no_waiter_privacy_and_free_text_applied_directly(env):
    job = env.jobs.create(kind="onboard", subject_id="application:nw", params={})
    env.jobs.set_status(job.id, "running")
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    try:
        for n, (kind, text, proposed) in enumerate([("privacy_grant", "May I read the wiki?", {"source": "session_history"}),
                                                    ("free_text", "Who owns billing?", {})], 1):
            fut = asyncio.run_coroutine_threadsafe(env.runner.ask(job.id, n, kind, text, proposed, None), loop)
            wait_for(lambda: env.broker.pending(job.id))
            fut.cancel()  # the run dies while waiting: job interrupted, question stays open
            wait_for(lambda: not env.broker.pending(job.id) and env.jobs.get(job.id).status == "interrupted")
            body = answer_body(job.id, n=n, value="team billing" if kind == "free_text" else None)
            assert env.client.post(f"/api/sessions/{job.id}/answer", json=body).status_code == 200
            env.jobs.set_status(job.id, "running")
        assert "session_history" in env.graph.get_node("party:user").props["private_source_grants"]
        evs = [e for e in env.events.list_after(job.id, 0) if e.type.value == "answer"]
        assert [e.payload["question_id"] for e in evs] == [f"ask:{job.id}:1", f"ask:{job.id}:2"]
        assert evs[1].payload["value"] == "team billing"
    finally:
        loop.call_soon_threadsafe(loop.stop)


def _open_node_question(env, node_id, proposed_node):
    """An open confirm_fact proposing a node, with the live waiter gone (the run died while waiting)."""
    job = env.jobs.create(kind="onboard", subject_id="application:nn", params={})
    env.jobs.set_status(job.id, "running")
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    fut = asyncio.run_coroutine_threadsafe(
        env.runner.ask(job.id, 1, "confirm_fact", "Is this a document?", {"node": proposed_node}, None), loop)
    wait_for(lambda: env.broker.pending(job.id))
    fut.cancel()
    wait_for(lambda: not env.broker.pending(job.id) and env.jobs.get(job.id).status == "interrupted")
    loop.call_soon_threadsafe(loop.stop)
    return job.id


def test_accept_nameless_proposed_node_becomes_locked_user_fact(env):
    nid = f"document:{uname('purpose')}"
    job_id = _open_node_question(env, nid, {"id": nid, "type": "document"})
    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id))
    assert r.status_code == 200 and r.json()["status"] == "answered"
    node = env.graph.get_node(nid)
    assert node.locked and node.source == "user:alice" and node.confidence == 1.0 and node.name


def test_edit_and_reject_nameless_proposed_node_still_work(env):
    nid = f"document:{uname('edit')}"
    job_id = _open_node_question(env, nid, {"id": nid, "type": "document"})
    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(
        job_id, action="edit", value={"node": {"id": nid, "type": "document", "name": "Purpose"}}))
    assert r.status_code == 200 and env.graph.get_node(nid).name == "Purpose" and env.graph.get_node(nid).locked
    rid = f"document:{uname('rej')}"
    job2 = _open_node_question(env, rid, {"id": rid, "type": "document"})
    r = env.client.post(f"/api/sessions/{job2}/answer", json=answer_body(job2, action="reject"))
    assert r.status_code == 200 and r.json()["status"] == "dismissed" and env.graph.get_node(rid) is None


def test_malformed_proposed_node_value_is_still_422(env):
    nid = f"document:{uname('bad')}"
    job_id = _open_node_question(env, nid, {"id": nid, "type": "document"})
    r = env.client.post(f"/api/sessions/{job_id}/answer", json=answer_body(job_id, action="edit", value="oops"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_answer"
