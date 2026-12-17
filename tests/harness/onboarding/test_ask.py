import asyncio

import psycopg
import pytest

from constellation.graph.models import Node, NodeType
from constellation.harness.onboarding.ask import AskUser, SessionContext
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.onboarding.tools import onboarding_registry
from constellation.harness.privacy import GraphGrantStore, PrivacyDenied, PrivacyGate
from constellation.questions.service import QuestionService
from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import AskAnswer
from constellation.sessions.store import PostgresEventLog

APP = "application:demo"


@pytest.fixture
def env(svc, db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE job_events")
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events=events)
    job = jobs.create(kind="onboard", subject_id=APP, params={})
    jobs.set_status(job.id, "running")
    broker = SessionBroker()
    qs = QuestionService(svc)
    gate = PrivacyGate(GraphGrantStore(svc))
    ask = AskUser(broker, events, jobs, qs, gate, job.id)
    return type("E", (), dict(svc=svc, events=events, jobs=jobs, job=job, broker=broker, qs=qs, gate=gate,
                              ask=ask, db_url=db_url))


def _node(svc, nid="document:api", **kw):
    svc.upsert_node(Node(id=nid, type=NodeType.DOCUMENT, name="api", props=kw.get("props", {"a": 1}),
                         confidence=0.5, source="model:claude:infer"), actor="model:claude:infer")
    return nid


async def _ask_and_answer(env, args, action, value=None, by="alice"):
    task = asyncio.create_task(env.ask(args))
    for _ in range(200):
        if env.broker.pending(env.job.id):
            break
        await asyncio.sleep(0.01)
    qid = env.broker.pending(env.job.id)[0]
    env.broker.resolve(qid, AskAnswer(question_id=qid, action=action, value=value, answered_by=by))
    return await task


def run(coro):
    return asyncio.run(coro)


def test_confirm_accept_locks_fact(env):
    nid = _node(env.svc)
    out = run(_ask_and_answer(env, {"kind": "confirm_fact", "text": "Is api a document?",
                                    "proposed": {"node": nid}, "target_id": nid}, "accept"))
    n = env.svc.get_node(nid)
    assert out["answer"] == {"action": "accept", "value": None}
    assert n.locked and n.confidence == 1.0 and n.source == "user:alice"


def test_confirm_reject_tombstones_and_not_resurrected(env):
    nid = _node(env.svc)
    run(_ask_and_answer(env, {"kind": "confirm_fact", "text": "Is api real?", "proposed": {"node": nid},
                              "target_id": nid}, "reject"))
    assert env.svc.get_node(nid) is None
    assert env.svc.store.get_node(nid, include_tombstoned=True).tombstoned
    env.svc.upsert_node(Node(id=nid, type=NodeType.DOCUMENT, name="api", confidence=0.8,
                             source="model:claude:infer"), actor="model:claude:infer")
    assert env.svc.get_node(nid) is None


def test_confirm_edit_changes_props(env):
    nid = _node(env.svc)
    run(_ask_and_answer(env, {"kind": "confirm_fact", "text": "Props right?", "proposed": {"node": nid},
                              "target_id": nid}, "edit", {"a": 2, "b": "x"}))
    assert env.svc.get_node(nid).props == {"a": 2, "b": "x"}


def test_privacy_grant_accept_and_reject(env):
    with pytest.raises(PrivacyDenied):
        env.gate.check("slack")
    out = run(_ask_and_answer(env, {"kind": "privacy_grant", "text": "May I read slack?",
                                    "proposed": {"source": "slack"}}, "accept"))
    env.gate.check("slack")
    assert out["answer"]["action"] == "accept"
    out = run(_ask_and_answer(env, {"kind": "privacy_grant", "text": "May I read chat?",
                                    "proposed": {"source": "chat"}}, "reject"))
    with pytest.raises(PrivacyDenied):
        env.gate.check("chat")
    assert out["answer"]["action"] == "reject"


def test_free_text_returns_text_and_not_in_graph(env):
    out = run(_ask_and_answer(env, {"kind": "free_text", "text": "Who owns billing?"}, "edit", "team blue"))
    assert out["answer"] == {"action": "edit", "value": "team blue"}
    assert env.svc.list_nodes() == []
    assert env.qs.get(out["question_id"]).status.value == "answered"


def test_status_and_event_order(env):
    nid = _node(env.svc)
    seen = []

    async def go():
        task = asyncio.create_task(env.ask({"kind": "confirm_fact", "text": "ok?", "proposed": {"n": 1},
                                            "target_id": nid}))
        for _ in range(200):
            if env.broker.pending(env.job.id):
                break
            await asyncio.sleep(0.01)
        seen.append(env.jobs.get(env.job.id).status)
        qid = env.broker.pending(env.job.id)[0]
        assert env.qs.get(qid).status.value == "open"  # row persisted before waiting
        env.broker.resolve(qid, AskAnswer(question_id=qid, action="accept", answered_by="bob"))
        await task
        seen.append(env.jobs.get(env.job.id).status)

    run(go())
    assert seen == ["waiting_for_user", "running"]
    evs = [(e.type.value, e.payload.get("status")) for e in env.events.list_after(env.job.id)]
    assert evs == [("state", "running"), ("question", None), ("state", "waiting_for_user"),
                   ("answer", None), ("state", "running")]
    assert env.events.list_after(env.job.id)[1].payload["question_id"] == f"ask:{env.job.id}:1"


def test_question_text_scrubbed(env):
    secret = "sk-ant-api03-" + "A1b2C3d4E5" * 4
    _ = run(_ask_and_answer(env, {"kind": "free_text", "text": f"Is key {secret} yours?"}, "edit", "no"))
    qid = f"ask:{env.job.id}:1"
    assert secret not in env.qs.get(qid).text
    assert all(secret not in str(e.payload) for e in env.events.list_after(env.job.id))


def test_cancel_leaves_question_open_and_interrupts(env):
    async def go():
        task = asyncio.create_task(env.ask({"kind": "free_text", "text": "Anyone?"}))
        for _ in range(200):
            if env.broker.pending(env.job.id):
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert env.jobs.get(env.job.id).status == "interrupted"
    assert env.qs.get(f"ask:{env.job.id}:1").status.value == "open"


def test_resume_does_not_reask_answered(env):
    args = {"kind": "free_text", "text": "Team name?"}
    first = run(_ask_and_answer(env, args, "edit", "blue"))
    again = run(env.ask(args))  # nobody answers: must return immediately
    assert again["answer"] == first["answer"] and again["question_id"] == first["question_id"]
    assert len([e for e in env.events.list_after(env.job.id) if e.type.value == "question"]) == 1


def test_resume_open_question_reuses_row(env):
    args = {"kind": "free_text", "text": "Team name?"}

    async def go():
        t = asyncio.create_task(env.ask(args))
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        env.jobs.set_status(env.job.id, "running")
        return await _ask_and_answer(env, args, "edit", "green")

    out = run(go())
    assert out["question_id"] == f"ask:{env.job.id}:1" and out["answer"]["value"] == "green"


def test_registry_only_has_ask_user_with_session(env):
    assert "ask_user" not in onboarding_registry(env.svc).names()
    ctx = SessionContext(env.broker, env.events, env.jobs, env.qs, env.job.id)
    reg = onboarding_registry(env.svc, session=ctx, gate=env.gate)
    assert "ask_user" in reg.names()
    assert "async" in reg.call("ask_user", {})["error"]
    assert "error" in run(reg.acall("ask_user", {"kind": "bogus", "text": "x"}))


def test_acall_runs_sync_tools(env):
    reg = onboarding_registry(env.svc)
    assert run(reg.acall("list_scanners", {}))["result"] is not None
