"""T120: chat statuses, new event types, sweep rule and ChatRunner turns. Private database constellation_t120."""

import asyncio
import os

import psycopg
import pytest

from constellation.agents.store import AgentStore
from constellation.graph.migrate import run_migrations
from constellation.graph.service import GraphService
from constellation.graph.store import PostgresGraphStore
from constellation.harness.base import RunResult
from constellation.harness.chat.runner import ChatRunner, TurnInProgress, chat_tool_registry
from constellation.harness.model_access import ModelAccess, model_access
from constellation.harness.onboarding.jobs import JobStore
from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import EventType, JobStatus, SessionEvent, can_move
from constellation.sessions.store import PostgresEventLog

ADMIN = os.environ.get("CHAT_TEST_ADMIN_URL", "postgresql://postgres:constellation_test@127.0.0.1:55442/postgres")
DB_URL = os.environ.get("CHAT_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_t120")
OK = ModelAccess(True, "anthropic", message="model access: test")
NO_ACCESS = model_access({})
FAKE = "AK" + "IA" + "ABCDEFGHIJKLMNOP"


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


class Reply:
    """Runtime double: records the task and answers with a fixed text."""

    def __init__(self, output="Hello from the agent", ok=True):
        self.output, self.ok, self.tasks, self.gate = output, ok, [], None

    async def run(self, agent_def, task, *, tools=(), skills=(), sink=None):
        self.tasks.append(task)
        if sink is not None:
            sink.append("assistant", {"text": self.output})
        await self.gate.wait() if self.gate else None
        return RunResult(ok=self.ok, output=self.output, turns=1, error=None if self.ok else "boom")


@pytest.fixture
def stack(db_url):
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events=events)
    graph = GraphService(PostgresGraphStore(db_url))
    return graph, events, jobs, AgentStore(db_url)


def runner_for(stack, runtime=None, access=OK):
    graph, events, jobs, agents = stack
    return ChatRunner(graph=graph, agents=agents, jobs=jobs, runtime=runtime or Reply(), events=events,
                      broker=SessionBroker(), access=lambda: access)


def new_chat(jobs, **params):
    return jobs.create(kind="chat", subject_id=None, params={"title": "t", **params}, layers=(), status="idle")


def kinds(events, job_id):
    return [e.type.value for e in events.list_after(job_id)]


def test_status_transition_table():
    table = {("running", "idle"), ("idle", "running"), ("idle", "interrupted"), ("interrupted", "idle")}
    for a, b in table:
        assert can_move(a, b), (a, b)
    for b in JobStatus:
        if ("idle", b.value) not in table:
            assert not can_move("idle", b), b
    assert not can_move("queued", "idle") and not can_move("waiting_for_user", "idle")
    assert not can_move("completed", "idle") and not can_move("idle", "completed")
    assert not can_move("idle", "partial") and not can_move("idle", "failed")


def test_new_event_payloads_validated():
    SessionEvent(seq=1, type="user_message", payload={"text": "hi"})
    SessionEvent(seq=1, type="turn", payload={"state": "start", "n": 1})
    SessionEvent(seq=1, type="message", payload={"role": "agent", "text": "x", "focus": "application:a"})
    for t, p in (("user_message", {"text": "x", "extra": 1}), ("turn", {"state": "middle", "n": 1}),
                 ("turn", {"state": "end", "n": 0}), ("turn", {"state": "end"})):
        with pytest.raises(Exception):
            SessionEvent(seq=1, type=t, payload=p)


def test_create_idle_and_set_status_cycle(stack):
    _, events, jobs, _ = stack
    job = new_chat(jobs)
    assert job.status == "idle" and job.steps == []
    jobs.set_status(job.id, "running")
    jobs.set_status(job.id, "idle")
    jobs.set_status(job.id, "interrupted")
    jobs.set_status(job.id, "idle")
    with pytest.raises(ValueError):
        jobs.set_status(job.id, "completed")
    assert [e.payload["status"] for e in events.list_after(job.id)] == ["running", "idle", "interrupted", "idle"]


def test_turn_events_order_and_idle(stack):
    graph, events, jobs, _ = stack
    rt = Reply("Two applications.")
    r = runner_for(stack, rt)
    job = new_chat(jobs)
    turn = r.begin_turn(job.id, "how many apps?")
    assert turn.n == 1 and jobs.get(job.id).status == "running"
    asyncio.run(r.run_turn(job.id, turn))
    assert jobs.get(job.id).status == "idle"
    evs = [(e.type.value, e.payload) for e in events.list_after(job.id) if e.type.value != "state"]
    assert evs == [("user_message", {"text": "how many apps?"}), ("turn", {"state": "start", "n": 1}),
                   ("message", {"role": "agent", "text": "Two applications."}), ("turn", {"state": "end", "n": 1})]
    assert rt.tasks[0].instruction == "how many apps?" and rt.tasks[0].context["history"] == []
    # second turn: history carries the first exchange, turn number advances
    t2 = r.begin_turn(job.id, "and teams?")
    assert t2.n == 2
    asyncio.run(r.run_turn(job.id, t2))
    assert rt.tasks[1].context["history"] == [{"role": "user", "text": "how many apps?"},
                                              {"role": "agent", "text": "Two applications."}]


def test_history_is_last_30_dialogue_events(stack):
    _, events, jobs, _ = stack
    r = runner_for(stack)
    job = new_chat(jobs)
    for i in range(40):
        events.append(job.id, EventType.USER_MESSAGE, {"text": f"m{i}"})
        events.append(job.id, EventType.STATE, {"status": "idle"})  # not dialogue
    turn = r.begin_turn(job.id, "last")
    hist = r._history(job.id, turn)
    assert len(hist) == 29 and hist[-1]["text"] == "m39" and hist[0]["text"] == "m11"
    asyncio.run(r.run_turn(job.id, turn))


def test_stored_strings_are_scrubbed(stack):
    _, events, jobs, _ = stack
    r = runner_for(stack, Reply(f"key {FAKE} end"))
    job = new_chat(jobs)
    turn = r.begin_turn(job.id, f"my token is {FAKE}")
    asyncio.run(r.run_turn(job.id, turn))
    dump = str([e.payload for e in events.list_after(job.id)])
    assert FAKE not in dump


def test_no_credentials_plain_message_and_idle(stack):
    _, events, jobs, _ = stack
    rt = Reply()
    r = runner_for(stack, rt, access=NO_ACCESS)
    job = new_chat(jobs)
    turn = r.begin_turn(job.id, "hello")
    asyncio.run(r.run_turn(job.id, turn))
    assert jobs.get(job.id).status == "idle" and rt.tasks == []
    msgs = [e.payload["text"] for e in events.list_after(job.id) if e.type.value == "message"]
    assert msgs == [NO_ACCESS.message]
    assert [e.payload["code"] for e in events.list_after(job.id) if e.type.value == "message"] == ["no_model_access"]
    assert "error" not in kinds(events, job.id)


def test_failed_run_reports_error_and_stays_idle(stack):
    _, events, jobs, _ = stack
    r = runner_for(stack, Reply("", ok=False))
    job = new_chat(jobs)
    asyncio.run(r.run_turn(job.id, r.begin_turn(job.id, "go")))
    errs = [e.payload for e in events.list_after(job.id) if e.type.value == "error"]
    assert errs and errs[0]["code"] == "turn_failed" and jobs.get(job.id).status == "idle"


def test_concurrent_turn_rejected(stack):
    _, _, jobs, _ = stack
    r = runner_for(stack)
    job = new_chat(jobs)
    r.begin_turn(job.id, "one")
    with pytest.raises(TurnInProgress):
        r.begin_turn(job.id, "two")


def test_interrupted_chat_accepts_next_message(stack):
    _, _, jobs, _ = stack
    r = runner_for(stack)
    job = new_chat(jobs)
    jobs.set_status(job.id, "interrupted")
    assert r.begin_turn(job.id, "back").n == 1
    assert jobs.get(job.id).status == "running"


def test_sweep_keeps_chat_idle_and_question_open(stack):
    graph, events, jobs, _ = stack
    from constellation.harness.onboarding.tools import onboarding_registry
    from constellation.harness.onboarding.ask import SessionContext
    from constellation.questions.models import QuestionStatus
    from constellation.questions.service import QuestionService

    chat = new_chat(jobs)
    onboard = jobs.create(kind="onboard", subject_id=None, params={})
    jobs.set_status(onboard.id, "running")
    jobs.set_status(chat.id, "running")
    broker = SessionBroker()
    session = SessionContext(broker=broker, events=events, jobs=jobs, questions=QuestionService(graph),
                             job_id=chat.id)
    reg = onboarding_registry(graph, session=session, model_id="claude")

    async def go():
        t = asyncio.create_task(reg.acall("ask_user", {"kind": "free_text", "text": "Which team owns billing?"}))
        for _ in range(100):
            if broker.pending(chat.id):
                break
            await asyncio.sleep(0.05)
        assert jobs.get(chat.id).status == "waiting_for_user"
        t.cancel()  # the process dies: nothing resolves the future
        await asyncio.gather(t, return_exceptions=True)

    asyncio.run(go())
    with psycopg.connect(DB_URL, autocommit=True) as c:  # as after a crash: left waiting_for_user
        c.execute("UPDATE jobs SET status='waiting_for_user' WHERE id=%s", (chat.id,))
    swept = jobs.sweep_interrupted()
    assert chat.id in swept and onboard.id in swept
    assert jobs.get(chat.id).status == "idle" and jobs.get(onboard.id).status == "interrupted"
    assert events.list_after(chat.id)[-1].payload == {"status": "idle"}
    open_q = QuestionService(graph).list_questions(group="session/session", status=QuestionStatus.OPEN)
    assert any(q.id.startswith(f"ask:{chat.id}:") for q in open_q)
    assert chat.id not in jobs.sweep_interrupted()


def test_chat_registry_falls_back_to_onboarding_tools(stack):
    graph, *_ = stack
    names = chat_tool_registry(graph, model_id="claude").names()
    assert "graph_upsert_node" in names
