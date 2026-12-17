"""Fix-up round Done-means 1 and 2 (T114): the interactive session end to end, with a scripted runtime that asks
one question through the real `ask_user` tool, the real orchestrator, event log, SSE route and answer route.
No model is called (the credentials check is satisfied by a fake env value that is never sent anywhere)."""
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.harness.base import RunResult
from tests.e2e.conftest import APP_ID, FIXTURE

CONN = "connector:logs_search-opensearch"
EDGE_ID = f"logs_in:{APP_ID}>{CONN}"
CRED_VARS = ("DEVEX_AI_GATEWAY_TOKEN", "ANTHROPIC_API_KEY", "CONSTELLATION_AUTH_MODE", "CLAUDE_CODE_USE_BEDROCK",
             "CLAUDE_CODE_USE_VERTEX", "AWS_REGION", "AWS_PROFILE")


class AskingStub:
    """Layer-2 runtime: writes one low-confidence fact, asks the user to confirm it (unless it was already asked)."""

    ask = True

    def __init__(self, registry):
        self.registry = registry

    async def run(self, agent_def, task, *, tools=(), skills=(), sink=None):
        r = self.registry
        await r.acall("graph_upsert_node", {
            "id": CONN, "type": "connector", "name": "opensearch", "confidence": 0.5, "path": "infer",
            "props": {"category": "logs_search", "subtype": "opensearch", "endpoint_ref": "OPENSEARCH_URL"}})
        await r.acall("graph_upsert_edge", {"type": "logs_in", "src": APP_ID, "dst": CONN, "confidence": 0.5,
                                            "path": "infer", "props": {"index_pattern": "sample-*"}})
        already = task.context.get("prior_answers")
        if self.ask and not already:
            out = await r.acall("ask_user", {
                "kind": "confirm_fact", "text": "Does sample-app log to OpenSearch?",
                "proposed": {"edge": {"type": "logs_in", "src": APP_ID, "dst": CONN}}})
            assert "result" in out, out
        return RunResult(ok=True, output="inferred logging", turns=2, cost_usd=0.0)


class NoAskStub(AskingStub):
    ask = False


def fresh_app(monkeypatch, db_url, runtime_class=AskingStub, creds=True):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(FIXTURE.parent))
    for v in CRED_VARS:
        monkeypatch.delenv(v, raising=False)
    if creds:
        monkeypatch.setenv("DEVEX_AI_GATEWAY_TOKEN", "fake-test-value")
    app = create_app()
    app.state.runtime_class = runtime_class
    return app


def wait_for(fn, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def start(client, **kw):
    r = client.post("/api/sessions", json={"name": "sample-app", "path": str(FIXTURE), "user": "alice", **kw})
    assert r.status_code == 202, r.text
    return r.json()


def view(client, job_id):
    return client.get(f"/api/sessions/{job_id}").json()


def terminal(client, job_id):
    return wait_for(lambda: (v := view(client, job_id))["status"] in ("completed", "partial", "failed") and v)


def read_sse(app, url, headers=None):
    frames, cur = [], {}
    with TestClient(app).stream("GET", url, headers=headers or {}) as r:
        assert r.status_code == 200
        for line in r.iter_lines():
            if line == "":
                if cur:
                    frames.append(cur)
                    cur = {}
            elif not line.startswith(":"):
                k, _, v = line.partition(": ")
                cur[k] = json.loads(v) if k == "data" else v
    return frames


@pytest.fixture
def sess(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db)
    with TestClient(app) as client:
        yield app, client, monkeypatch, empty_db


def test_session_start_question_answer_graph_rescan(sess):
    app, client, mp, _ = sess
    graph = app.state.graph_service
    s = start(client)
    job_id = s["job_id"]
    got = {}
    t = threading.Thread(target=lambda: got.update(frames=read_sse(app, f"/api/sessions/{job_id}/events")))
    t.start()

    v = wait_for(lambda: (v := view(client, job_id))["questions"] and v)  # watch it work: it asks inline
    assert v["status"] == "waiting_for_user"
    q = v["questions"][0]
    assert q["id"] == f"ask:{job_id}:1" and q["group"] == f"{APP_ID}/session" and q["status"] == "open"
    low = graph.get_edge(EDGE_ID)
    assert low.confidence == 0.5 and not low.locked and low.source.startswith("model:")

    r = client.post(f"/api/sessions/{job_id}/answer",
                    json={"question_id": q["id"], "action": "accept", "answered_by": "alice"})
    assert r.status_code == 200, r.text
    t.join(30)
    assert not t.is_alive()

    final = terminal(client, job_id)
    assert final["status"] == "completed" and final["questions"] == []
    frames = got["frames"]
    seqs = [f["data"]["seq"] for f in frames if "id" in f]
    assert seqs == list(range(1, len(seqs) + 1))  # no gaps
    types = [f["event"] for f in frames]
    assert types[-1] == "end" and {"state", "layer", "question", "answer", "graph_change"} <= set(types)
    assert types.index("question") < types.index("answer")
    states = [f["data"]["payload"]["status"] for f in frames if f["event"] == "state"]
    assert "waiting_for_user" in states and states[-1] == "completed"
    changes = [f["data"]["payload"] for f in frames if f["event"] == "graph_change"]
    assert any(c["target_id"] == EDGE_ID and c["source"].startswith("model:") for c in changes)
    live = [c for c in changes if c["target_id"] == EDGE_ID and c["source"] == "user:alice"]
    assert live and live[-1]["confidence"] == 1.0  # the answer landed on the graph, visible in the stream

    edge = graph.get_edge(EDGE_ID)  # locked user fact
    assert edge.locked and edge.source == "user:alice" and edge.confidence == 1.0

    after = client.get(f"/api/sessions/{job_id}/events", params={"after": seqs[2]}).text  # reconnect replays the log
    assert f"id: {seqs[3]}\n" in after and f"id: {seqs[2]}\n" not in after and after.rstrip().endswith("data: {}")

    mp.setattr(app.state, "runtime_class", NoAskStub)  # rescan the same path: the model re-asserts at 0.5
    rescan = start(client)
    again = terminal(client, rescan["job_id"])
    assert again["status"] == "completed" and again["questions"] == []
    edge = graph.get_edge(EDGE_ID)
    assert edge.locked and edge.source == "user:alice" and edge.confidence == 1.0


def test_restart_keeps_question_answer_while_interrupted_then_resume(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db)
    with TestClient(app) as client:
        job_id = start(client)["job_id"]
        q = wait_for(lambda: (v := view(client, job_id))["questions"] and v)["questions"][0]
        app2 = fresh_app(monkeypatch, empty_db)
        with TestClient(app2) as c2:
            graph = app2.state.graph_service
            v = view(c2, job_id)  # the startup sweep marked it; the question stays open
            assert v["status"] == "interrupted" and [x["id"] for x in v["questions"]] == [q["id"]]
            assert c2.post(f"/api/sessions/{job_id}/answer", json={"question_id": "ask:nope:1", "action": "accept"}
                           ).json()["detail"]["code"] == "question_not_found"
            r = c2.post(f"/api/sessions/{job_id}/answer",
                        json={"question_id": q["id"], "action": "accept", "answered_by": "alice"})
            assert r.status_code == 200, r.text  # stored and applied although the job is interrupted
            edge = graph.get_edge(EDGE_ID)
            assert edge.locked and edge.source == "user:alice" and edge.confidence == 1.0
            assert c2.post(f"/api/sessions/{job_id}/answer",
                           json={"question_id": q["id"], "action": "accept"}).json()["detail"]["code"] == "question_closed"

            assert c2.post(f"/api/sessions/{job_id}/resume").status_code == 202
            done = terminal(c2, job_id)
            assert done["status"] == "completed" and done["questions"] == []
            assert c2.post(f"/api/sessions/{job_id}/resume").json()["detail"]["code"] == "not_resumable"
            frames = read_sse(app2, f"/api/sessions/{job_id}/events")
            kinds = [f["event"] for f in frames]
            assert kinds.count("question") == 1 and kinds.count("answer") == 1  # not re-asked on resume
            assert [f["data"]["payload"]["status"] for f in frames if f["event"] == "state"][-4:] == [
                "waiting_for_user", "interrupted", "running", "completed"]
            edge = graph.get_edge(EDGE_ID)
            assert edge.locked and edge.source == "user:alice"


def test_no_credentials_job_is_partial_with_clear_message(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db, creds=False)
    with TestClient(app) as client:
        job_id = start(client)["job_id"]
        job = terminal(client, job_id)
        print(json.dumps({k: job[k] for k in ("status", "error", "steps")}, indent=2, default=str))
        assert job["status"] == "partial"
        steps = {s["name"]: s for s in job["steps"]}
        assert steps["layer1_scan"]["status"] == "succeeded" and steps["layer3_questions"]["status"] == "succeeded"
        l2 = steps["layer2_infer"]
        assert l2["status"] == "skipped" and l2["error_code"] == "no_model_credentials"
        assert "DEVEX_AI_GATEWAY_TOKEN" in l2["error"] and "ANTHROPIC_API_KEY" in l2["error"]
        assert "no model credentials" in job["error"]
        ev = client.get(f"/api/sessions/{job_id}/events").text
        assert '"code":"no_model_credentials"' in ev
