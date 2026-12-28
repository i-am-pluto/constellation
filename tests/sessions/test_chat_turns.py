"""Chat and job state transitions, event payload validation and the restart sweep on the real store."""

from __future__ import annotations

import os

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import EventType, JobStatus, SessionEvent, can_move
from constellation.workflows.sessions.store import PostgresEventLog

DB_URL = os.environ.get(
    "SESSIONS_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {exc}")
    return DB_URL


@pytest.fixture
def stack(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("TRUNCATE job_events, jobs RESTART IDENTITY CASCADE")
    events = PostgresEventLog(db_url)
    return events, JobStore(db_url, events=events)


def new_chat(jobs: JobStore, **params):
    return jobs.create(kind="chat", subject_id=None, params={"title": "t", **params}, layers=(), status="idle")


def test_status_transition_table():
    allowed = {("running", "idle"), ("idle", "running"), ("idle", "interrupted"), ("interrupted", "idle"),
               ("interrupted", "running")}
    for start, end in allowed:
        assert can_move(start, end), (start, end)
    for status in JobStatus:
        if ("idle", status.value) not in allowed:
            assert not can_move("idle", status), status
    assert not can_move("queued", "idle")
    assert not can_move("completed", "idle") and not can_move("idle", "completed")
    assert not can_move("idle", "partial") and not can_move("idle", "failed")
    with pytest.raises(ValueError):
        can_move("waiting_for_user", "idle")


def test_event_payloads_validated():
    SessionEvent(seq=1, type="user_message", payload={"text": "hi"})
    SessionEvent(seq=1, type="turn", payload={"state": "start", "n": 1})
    SessionEvent(seq=1, type="message_delta", payload={"text": "a"})
    SessionEvent(seq=1, type="message", payload={"role": "agent", "text": "x", "focus": "application:a"})
    SessionEvent(seq=1, type="proposal", payload={"id": "p1", "kind": "graph_change", "payload": {"a": 1}})
    SessionEvent(seq=1, type="proposal_decided", payload={"id": "p1", "status": "applied"})
    SessionEvent(seq=1, type="tool", payload={"name": "search_graph", "summary": "query=x"})
    for event_type, payload in (
        ("user_message", {"text": "x", "extra": 1}),
        ("turn", {"state": "middle", "n": 1}),
        ("turn", {"state": "end", "n": 0}),
        ("turn", {"state": "end"}),
        ("message_delta", {"text": "x", "extra": 1}),
        ("proposal", {"id": "p1", "kind": "graph_change"}),
        ("proposal_decided", {"id": "p1"}),
        ("message", {"role": "user", "text": "x"}),
    ):
        with pytest.raises(ValueError):
            SessionEvent(seq=1, type=event_type, payload=payload)


def test_chat_status_cycle(stack):
    events, jobs = stack
    job = new_chat(jobs)
    assert job.status == "idle" and job.steps == []
    jobs.set_status(job.id, "running")
    jobs.set_status(job.id, "idle")
    jobs.set_status(job.id, "interrupted")
    jobs.set_status(job.id, "idle")
    with pytest.raises(ValueError):
        jobs.set_status(job.id, "completed")
    assert [event.payload["status"] for event in events.list_after(job.id)] == [
        "running", "idle", "interrupted", "idle"]


def test_sweep_moves_running_chat_to_idle_and_onboard_to_interrupted(stack):
    events, jobs = stack
    chat = new_chat(jobs)
    onboard = jobs.create(kind="onboard", subject_id=None, params={})
    jobs.set_status(chat.id, "running")
    jobs.set_status(onboard.id, "running")
    queued = jobs.create(kind="onboard", subject_id=None, params={})

    swept = jobs.sweep_interrupted()
    assert chat.id in swept and onboard.id in swept and queued.id not in swept
    assert jobs.get(chat.id).status == "idle" and jobs.get(onboard.id).status == "interrupted"
    chat_events = events.list_after(chat.id, 0)
    assert chat_events[-2].payload == {"status": "idle"}
    assert chat_events[-1].type == EventType.ERROR and chat_events[-1].payload["code"] == "interrupted"
    assert events.list_after(onboard.id, 0)[-1].payload == {"status": "interrupted"}
    assert jobs.sweep_interrupted() == []
