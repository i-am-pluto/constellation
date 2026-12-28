"""Chat API: create/read chats, send streaming turns, decide proposals and answer session questions."""

from __future__ import annotations

import os
import time
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient

from constellation.workflows.sessions import event_stream
from constellation.api.app import create_app
from constellation.agent.run import dependencies as agent_dependencies
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.models import Node, NodeType
from constellation.workflows.tools.scripted import ScriptedRuntime
from constellation.workflows.questions.models import QuestionStatus
from constellation.workflows.sessions.models import EventType

DB_URL = os.environ.get(
    "SESSIONS_API_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)
TRUNCATE = (
    "TRUNCATE job_events, run_transcripts, agent_runs, agent_defs, answers, questions, proposals, vendors,"
    " vendor_tokens, jobs, scan_state, graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE"
)
USER = "user:test"


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {exc}")
    return DB_URL


@pytest.fixture
def env(db_url, monkeypatch):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute(TRUNCATE)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CONSTELLATION_PUBLIC_URL", "http://constellation.test")
    agent_dependencies._default_store = None
    app = create_app()
    runtime = ScriptedRuntime(app.state.run_tokens, app.state.tool_services, scripts=[])
    app.state.harness_runtime = runtime
    state = SimpleNamespace(app=app, graph=app.state.graph_service, jobs=app.state.jobs,
                            events=app.state.event_log, services=app.state.tool_services, runtime=runtime,
                            db_url=db_url)
    with TestClient(app) as client:
        state.client = client
        yield state


def wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out")


def dialogue(env, chat_id):
    return [(event.type.value, event.payload) for event in env.events.list_after(chat_id)
            if event.type != EventType.STATE]


def wait_turn_done(env, chat_id, n=1):
    wait_for(lambda: env.jobs.get(chat_id).status == "idle" and any(
        event.type == EventType.TURN and event.payload == {"state": "end", "n": n}
        for event in env.events.list_after(chat_id)))


def send_and_wait(env, chat_id, text, script, n=1):
    env.runtime.scripts.append(script)
    response = env.client.post(f"/api/chat/{chat_id}/messages", json={"text": text})
    assert response.status_code == 202, response.text
    assert response.json() == {"turn": n}
    wait_turn_done(env, chat_id, n)


def test_create_list_get(env):
    response = env.client.post("/api/chat", json={"title": "Billing questions"})
    assert response.status_code == 201
    chat = response.json()
    assert chat["status"] == "idle" and chat["title"] == "Billing questions" and chat["steps"] == []
    assert chat["kind"] == "chat" and chat["open_questions"] == [] and chat["application_id"] is None
    assert env.client.post("/api/chat", json={}).json()["title"] == "New chat"
    listed = env.client.get("/api/chat").json()
    mine = next(item for item in listed if item["id"] == chat["id"])
    assert mine["title"] == "Billing questions" and mine["status"] == "idle" and mine["last_message"] is None
    assert env.client.get(f"/api/chat/{chat['id']}").json()["id"] == chat["id"]
    for response in (env.client.get("/api/chat/nope"),
                     env.client.post("/api/chat/nope/messages", json={"text": "x"})):
        assert response.status_code == 404 and response.json()["error"]["code"] == "chat_not_found"


def test_create_with_application(env):
    env.graph.upsert_node(Node(id="application:chat-demo", type=NodeType.APPLICATION, name="chat-demo",
                               confidence=1.0, source=USER), actor=USER)
    created = env.client.post("/api/chat", json={"application_id": "application:chat-demo"}).json()
    assert created["application_id"] == "application:chat-demo"
    response = env.client.post("/api/chat", json={"application_id": "application:missing"})
    assert response.status_code == 404 and response.json()["error"]["code"] == "application_not_found"


def test_chat_ids_not_mixed_with_other_jobs(env):
    job = env.jobs.create(kind="onboard", subject_id=None, params={})
    assert env.client.get(f"/api/chat/{job.id}").status_code == 404
    assert job.id not in [chat["id"] for chat in env.client.get("/api/chat").json()]


def test_send_message_streams_turn_resumes_session_and_returns_to_idle(env):
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    send_and_wait(env, chat_id, "  what apps exist?  ", [("delta", "Hel"), ("delta", "lo")])
    assert dialogue(env, chat_id) == [
        ("user_message", {"text": "what apps exist?"}),
        ("turn", {"state": "start", "n": 1}),
        ("message_delta", {"text": "Hel"}),
        ("message_delta", {"text": "lo"}),
        ("message", {"role": "agent", "text": "Hello"}),
        ("turn", {"state": "end", "n": 1}),
    ]
    assert [event.payload["status"] for event in env.events.list_after(chat_id)
            if event.type == EventType.STATE] == ["running", "idle"]
    first = env.runtime.requests[0]
    assert first.prompt == "what apps exist?" and first.resume is False
    assert "search_graph" in first.allowed_tools[0] or any("search_graph" in tool for tool in first.allowed_tools)
    assert env.jobs.get(chat_id).params["harness_session_id"] == "session-1"

    send_and_wait(env, chat_id, "and teams?", [("delta", "One team.")], n=2)
    second = env.runtime.requests[1]
    assert second.resume is True and second.session_id == "session-1"
    assert "and teams?" in second.prompt and "what apps exist?" not in second.prompt
    view = env.client.get(f"/api/chat/{chat_id}").json()
    assert view["status"] == "idle" and view["last_seq"] == env.events.last_seq(chat_id)
    assert env.client.get("/api/chat").json()[0]["last_message"] == "One team."


def test_empty_message_rejected(env):
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    for text in ("", "   \n"):
        response = env.client.post(f"/api/chat/{chat_id}/messages", json={"text": text})
        assert response.status_code == 422 and response.json()["error"]["code"] == "empty_message"
    assert env.events.last_seq(chat_id) == 0 and env.jobs.get(chat_id).status == "idle"


def test_second_message_while_turn_runs_is_409(env):
    import threading

    release = threading.Event()
    original_run = env.runtime.run

    async def blocked_run(request, on_event=None):
        while not release.is_set():
            import asyncio

            await asyncio.sleep(0.01)
        return await original_run(request, on_event)

    env.runtime.run = blocked_run
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    env.runtime.scripts.append([("delta", "one")])
    assert env.client.post(f"/api/chat/{chat_id}/messages", json={"text": "one"}).status_code == 202
    response = env.client.post(f"/api/chat/{chat_id}/messages", json={"text": "two"})
    assert response.status_code == 409 and response.json()["error"]["code"] == "turn_in_progress"
    assert [payload["text"] for kind, payload in dialogue(env, chat_id) if kind == "user_message"] == ["one"]
    release.set()
    wait_turn_done(env, chat_id, 1)
    env.runtime.run = original_run
    send_and_wait(env, chat_id, "three", [("delta", "ok")], n=2)


def test_not_ready_harness_leaves_chat_idle_with_clear_message(env):
    env.runtime.ready = False
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    send_and_wait(env, chat_id, "hello", [("delta", "unused")])
    assert [payload for kind, payload in dialogue(env, chat_id) if kind == "message"] == [
        {"role": "agent", "text": env.runtime.readiness().message, "code": "harness_not_ready"}]
    assert env.runtime.requests == []
    assert env.jobs.get(chat_id).status == "idle"


def test_failed_run_emits_error_and_turn_stays_idle(env):
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    send_and_wait(env, chat_id, "go", [("fail", "budget exceeded")])
    errors = [payload for kind, payload in dialogue(env, chat_id) if kind == "error"]
    assert errors and errors[-1]["code"] == "harness_failed" and "budget" in errors[-1]["message"]
    assert env.jobs.get(chat_id).status == "idle"


def test_proposal_does_not_block_turn_and_accept_applies_once(env):
    env.graph.upsert_node(Node(id="application:pay", type=NodeType.APPLICATION, name="pay",
                               confidence=1.0, source=USER), actor=USER)
    chat_id = env.client.post("/api/chat", json={"application_id": "application:pay"}).json()["id"]
    spec = {"id": "party:payments", "type": "party", "name": "payments", "props": {"kind": "team"}}
    send_and_wait(env, chat_id, "who owns pay?", [
        ("tool", "propose_graph_change", {"kind": "node", "spec": spec, "reason": "README says so"}),
        ("delta", "I proposed the payments team."),
    ])
    kinds = [kind for kind, _ in dialogue(env, chat_id)]
    assert kinds.index("proposal") < kinds.index("message") < len(kinds) - 1
    proposal_events = [payload for kind, payload in dialogue(env, chat_id) if kind == "proposal"]
    assert len(proposal_events) == 1
    card = proposal_events[0]
    assert card["kind"] == "graph_change" and card["payload"]["spec"] == spec
    assert card["reason"] == "README says so"
    proposal_id = card["id"]

    response = env.client.post(f"/api/chat/{chat_id}/proposals/{proposal_id}",
                               json={"action": "accept", "by": "alice"})
    assert response.status_code == 200, response.text
    decided = response.json()
    assert decided["status"] == "applied" and decided["decided_by"] == "alice"
    node = env.graph.get_node("party:payments")
    assert node.locked and node.source == "user:alice" and node.confidence == 1.0
    decided_events = [payload for kind, payload in dialogue(env, chat_id) if kind == "proposal_decided"]
    assert decided_events[-1]["id"] == proposal_id and decided_events[-1]["status"] == "applied"

    again = env.client.post(f"/api/chat/{chat_id}/proposals/{proposal_id}", json={"action": "reject"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "proposal_closed" == again.json()["detail"]["code"]
    assert env.graph.get_node("party:payments").source == "user:alice"


def test_proposal_reject_edit_and_errors(env):
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    other_chat = env.client.post("/api/chat", json={}).json()["id"]
    base_spec = {"id": "party:a", "type": "party", "name": "a", "props": {"kind": "team"}}
    rejected = env.services.proposals.create(chat_id=chat_id, kind="graph_change",
                                             payload={"kind": "node", "spec": base_spec})
    response = env.client.post(f"/api/chat/{chat_id}/proposals/{rejected.id}", json={"action": "reject"})
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    assert env.graph.get_node("party:a") is None

    edited = env.services.proposals.create(chat_id=chat_id, kind="graph_change",
                                           payload={"kind": "node", "spec": base_spec})
    edited_spec = {"id": "party:b", "type": "party", "name": "b", "props": {"kind": "team"}}
    response = env.client.post(f"/api/chat/{chat_id}/proposals/{edited.id}",
                               json={"action": "edit", "value": edited_spec, "by": "bob"})
    assert response.status_code == 200 and response.json()["status"] == "applied"
    assert env.graph.get_node("party:b").source == "user:bob"
    assert env.graph.get_node("party:a") is None

    assert env.client.post(f"/api/chat/{other_chat}/proposals/{edited.id}",
                           json={"action": "accept"}).json()["error"]["code"] == "proposal_not_found"
    assert env.client.post(f"/api/chat/{chat_id}/proposals/unknown",
                           json={"action": "accept"}).json()["error"]["code"] == "proposal_not_found"
    assert env.client.post(f"/api/chat/{chat_id}/proposals/{edited.id}",
                           json={"action": "maybe"}).status_code == 422


def test_answer_proposal_and_session_answer_route(env):
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    question = env.services.questions.add_question(
        scope=chat_id, subject_id="application:checkout", group="application:checkout/questions",
        text="Who owns checkout?")
    proposal = env.services.proposals.create(chat_id=chat_id, kind="answer", payload={
        "question_id": question.id, "question": question.text, "action": "edit", "value": "payments"})
    response = env.client.post(f"/api/chat/{chat_id}/proposals/{proposal.id}", json={"action": "accept"})
    assert response.status_code == 200 and response.json()["status"] == "applied"
    assert env.services.questions.get(question.id).status == QuestionStatus.ANSWERED
    answer_event = [call for call in env.client.get("/api/chat").json()]
    assert isinstance(answer_event, list)

    second = env.services.questions.add_question(
        scope=chat_id, subject_id="application:checkout", group="application:checkout/questions",
        text="Which team on call?")
    response = env.client.post(f"/api/chat/{chat_id}/answer",
                               json={"question_id": second.id, "action": "accept", "value": "platform",
                                     "answered_by": "alice"})
    assert response.status_code == 200 and response.json()["status"] == "answered"
    assert env.services.questions.get(second.id).status == QuestionStatus.ANSWERED
    answer_events = [event for event in env.events.list_after(chat_id) if event.type == EventType.ANSWER]
    assert answer_events[-1].payload["question_id"] == second.id


def test_events_route_never_ends_for_chat_and_resume_returns_to_idle(env, monkeypatch):
    monkeypatch.setattr(event_stream, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(event_stream, "POLL_SECONDS", 0.02)
    chat_id = env.client.post("/api/chat", json={}).json()["id"]
    send_and_wait(env, chat_id, "hi", [("delta", "done")])
    env.jobs.set_status(chat_id, "interrupted")  # unlike an onboarding job, a chat stream still never ends
    lines, beats = [], 0
    with env.client.stream("GET", f"/api/chat/{chat_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            lines.append(line)
            beats += line == ": hb"
            if beats >= 2:
                break
    event_lines = [line.split(": ", 1)[1] for line in lines if line.startswith("event: ")]
    assert event_lines and "end" not in event_lines
    assert "message" in event_lines and "message_delta" in event_lines

    assert env.client.post(f"/api/sessions/{chat_id}/resume").status_code == 202
    assert env.jobs.get(chat_id).status == "idle"
    assert env.client.post(f"/api/sessions/{chat_id}/resume").status_code == 202
