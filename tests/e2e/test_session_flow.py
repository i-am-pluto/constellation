"""The interactive session end to end: onboarding leaves questions open, answers lock user facts, SSE replays."""

from __future__ import annotations

import json
import time

import psycopg
from fastapi.testclient import TestClient

from constellation.graph.model.models import Node, NodeType
from constellation.workflows.onboarding.seeding import seed_graph
from tests.e2e.conftest import (APP_ID, CONN, EDGE_ID, FIXTURE, QUESTION_TEXT, fresh_app,
                                onboarding_script)


def wait_for(fn, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")


def start(client, **kw):
    r = client.post("/api/sessions", json={"name": "sample-app", "path": str(FIXTURE), "user": "alice", **kw})
    assert r.status_code == 202, r.text
    return r.json()


def view(client, job_id):
    return client.get(f"/api/sessions/{job_id}").json()


def terminal(client, job_id):
    return wait_for(lambda: (v := view(client, job_id))["status"] in
                    ("completed", "partial", "failed", "interrupted") and v)


def read_sse(client, url, headers=None):
    frames, cur = [], {}
    with client.stream("GET", url, headers=headers or {}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line == "":
                if cur:
                    frames.append(cur)
                    cur = {}
            elif not line.startswith(":"):
                k, _, v = line.partition(": ")
                cur[k] = json.loads(v) if k == "data" else v
    return frames


def test_session_start_question_answer_graph_rescan(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db)
    runtime = app.state.test_runtime
    with TestClient(app) as client:
        graph = app.state.graph_service
        runtime.scripts.append(onboarding_script(ask=True))
        s = start(client)
        job_id = s["job_id"]
        v = wait_for(lambda: (v := view(client, job_id))["status"] == "completed"
                     and v["questions"] and v)
        assert v["status"] == "completed"  # non-blocking: the job finished with an open question
        q = v["questions"][0]
        assert q["id"] == f"ask:{job_id}:1" and q["group"] == f"{APP_ID}/questions" and q["status"] == "open"
        assert q["proposed"]["edge"]["type"] == "logs_in"
        low = graph.get_edge(EDGE_ID)
        assert low.confidence == 0.5 and not low.locked and low.source.startswith("model:")

        r = client.post(f"/api/sessions/{job_id}/answer",
                        json={"question_id": q["id"], "action": "accept", "answered_by": "alice"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "answered"

        frames = read_sse(client, f"/api/sessions/{job_id}/events")
        seqs = [f["data"]["seq"] for f in frames if "id" in f]
        assert seqs == list(range(1, len(seqs) + 1))  # no gaps
        types = [f["event"] for f in frames]
        assert types[-1] == "end" and "answer" in types and "question" not in types
        assert {"state", "layer", "message", "graph_change", "answer"} <= set(types)
        states = [f["data"]["payload"]["status"] for f in frames if f["event"] == "state"]
        assert states[-1] == "completed" and "waiting_for_user" not in states
        changes = [f["data"]["payload"] for f in frames if f["event"] == "graph_change"]
        assert any(c["target_id"] == EDGE_ID and c["source"].startswith("model:") for c in changes)

        edge = graph.get_edge(EDGE_ID)  # locked user fact
        assert edge.locked and edge.source == "user:alice" and edge.confidence == 1.0
        assert edge.props == {"index_pattern": "sample-*"}

        after = read_sse(client, f"/api/sessions/{job_id}/events", headers={"Last-Event-ID": str(seqs[2])})
        assert [f["data"]["seq"] for f in after if "id" in f] == seqs[3:]
        assert after[-1]["event"] == "end"
        via_query = read_sse(client, f"/api/sessions/{job_id}/events?after={seqs[2]}")
        assert via_query == after

        runtime.scripts.append(onboarding_script(ask=False))  # rescan: model re-asserts at 0.5, no question
        rescan = start(client)
        again = terminal(client, rescan["job_id"])
        assert again["status"] == "completed" and again["questions"] == []
        edge = graph.get_edge(EDGE_ID)
        assert edge.locked and edge.source == "user:alice" and edge.confidence == 1.0


def test_restart_keeps_question_answer_while_interrupted_then_resume(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db)
    with TestClient(app) as client:
        graph = app.state.graph_service
        app_id, repo_id = seed_graph(graph, name="sample-app", user="alice", path=str(FIXTURE),
                                     repo_url=None, aliases=["sample-app"])
        graph.upsert_node(Node(id=CONN, type=NodeType.CONNECTOR, name="opensearch",
                               props={"category": "logs", "subtype": "opensearch",
                                      "endpoint_ref": "OPENSEARCH_URL"},
                               confidence=0.5, source="model:claude:infer"), actor="model:claude:infer")
        params = {"name": "sample-app", "path": str(FIXTURE), "repo_url": None, "user": "alice",
                  "app_id": app_id, "repo_id": repo_id, "aliases": ["sample-app"]}
        job = app.state.jobs.create(kind="onboard", subject_id=app_id, params=params)
        app.state.jobs.set_status(job.id, "running")  # left running by a process that dies
        edge_spec = {"type": "logs_in", "src": app_id, "dst": CONN,
                     "props": {"index_pattern": "sample-*"}}
        q = app.state.questions.add_question(scope=job.id, subject_id=app_id,
                                            group=f"{app_id}/questions", text=QUESTION_TEXT,
                                            proposed={"edge": edge_spec})

        app2 = fresh_app(monkeypatch, empty_db, scripts=[onboarding_script(ask=True)])
        with TestClient(app2) as c2:
            graph2 = app2.state.graph_service
            v = view(c2, job.id)  # the startup sweep marked it interrupted; the question stays open
            assert v["status"] == "interrupted" and [x["id"] for x in v["questions"]] == [q.id]
            assert c2.post(f"/api/sessions/{job.id}/answer",
                           json={"question_id": "ask:nope:1", "action": "accept"}
                           ).json()["detail"]["code"] == "question_not_found"
            r = c2.post(f"/api/sessions/{job.id}/answer",
                        json={"question_id": q.id, "action": "accept", "answered_by": "alice"})
            assert r.status_code == 200, r.text  # stored and applied although the job is interrupted
            stored = graph2.get_edge(EDGE_ID)
            assert stored.locked and stored.source == "user:alice" and stored.confidence == 1.0
            assert c2.post(f"/api/sessions/{job.id}/answer",
                           json={"question_id": q.id, "action": "accept"}
                           ).json()["detail"]["code"] == "question_closed"

            assert c2.post(f"/api/sessions/{job.id}/resume").status_code == 202
            done = terminal(c2, job.id)
            assert done["status"] == "completed" and done["questions"] == []
            assert c2.post(f"/api/sessions/{job.id}/resume").json()["detail"]["code"] == "not_resumable"

            frames = read_sse(c2, f"/api/sessions/{job.id}/events")
            kinds = [f["event"] for f in frames]
            assert kinds.count("question") == 0 and kinds.count("answer") == 1
            states = [f["data"]["payload"]["status"] for f in frames if f["event"] == "state"]
            assert states[-4:] == ["running", "interrupted", "running", "completed"]
            final = graph2.get_edge(EDGE_ID)
            assert final.locked and final.source == "user:alice"
            prompt = app2.state.test_runtime.requests[0].prompt
            assert "resumes an earlier one" in prompt and QUESTION_TEXT in prompt
            with psycopg.connect(empty_db) as c:
                count = c.execute("SELECT count(*) FROM questions WHERE id LIKE %s",
                                  (f"ask:{job.id}:%",)).fetchone()[0]
            assert count == 1  # the resume did not duplicate the question


def test_not_ready_harness_job_is_partial_with_clear_message(empty_db, monkeypatch):
    app = fresh_app(monkeypatch, empty_db, ready=False)
    with TestClient(app) as client:
        job_id = start(client)["job_id"]
        job = terminal(client, job_id)
        assert job["status"] == "partial"
        steps = {s["name"]: s for s in job["steps"]}
        assert steps["layer1_scan"]["status"] == "succeeded" and steps["layer3_questions"]["status"] == "succeeded"
        l2 = steps["layer2_infer"]
        assert l2["status"] == "skipped" and l2["error_code"] == "harness_not_ready"
        assert "Claude Code" in l2["error"] and "layer2_infer skipped" in job["error"]
        assert app.state.test_runtime.requests == []
        ev = client.get(f"/api/sessions/{job_id}/events").text
        assert '"code":"harness_not_ready"' in ev
