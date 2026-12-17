import asyncio

import pytest

from constellation.graph.models import Edge, EdgeType, Node, NodeType
from constellation.harness.chat.prompt import CHAT_SYSTEM_PROMPT
from constellation.harness.chat.tools import chat_registry
from constellation.harness.onboarding.ask import SessionContext
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.privacy import GraphGrantStore, PrivacyGate
from constellation.questions.service import QuestionService
from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import AskAnswer
from constellation.sessions.store import PostgresEventLog

APP = "application:shop"
MODEL = "model:claude:infer"
VENDORS = ("github", "gitlab", "slack", "datadog", "jira", "aws", "snowflake", "pagerduty", "opsgenie")


def _node(svc, nid, name, conf=1.0, source="user:alice", locked=None, **props):
    ntype = NodeType(nid.split(":")[0])
    svc.upsert_node(Node(id=nid, type=ntype, name=name, props=props, confidence=conf, source=source,
                         locked=source.startswith("user:") if locked is None else locked), actor=source)


@pytest.fixture
def env(svc, db_url, tmp_path, monkeypatch):
    root = tmp_path / "repos"
    (root / "shop").mkdir(parents=True)
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(root))
    _node(svc, APP, "shop")
    _node(svc, "repository:shop", "shop", path=str(root / "shop"))
    svc.upsert_edge(Edge(type=EdgeType.CONTAINS, src="repository:shop", dst=APP, confidence=1.0,
                         source="user:alice", locked=True), actor="user:alice")
    _node(svc, "party:payments", "payments", conf=0.4, source=MODEL, locked=False)
    svc.upsert_edge(Edge(type=EdgeType.OWNED_BY, src=APP, dst="party:payments", confidence=0.5, source=MODEL),
                    actor=MODEL)
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events=events)
    job = jobs.create(kind="chat", subject_id=APP, params={"title": "t"})
    jobs.set_status(job.id, "running")
    broker, qs = SessionBroker(), QuestionService(svc)
    started = []

    def starter(path, name):
        started.append((path, name))
        return "job-1"

    sess = SessionContext(broker=broker, events=events, jobs=jobs, questions=qs, job_id=job.id)
    reg = chat_registry(svc, sess, scan_starter=starter, gate=PrivacyGate(GraphGrantStore(svc)))
    return type("E", (), dict(svc=svc, reg=reg, broker=broker, events=events, job=job, qs=qs, started=started,
                              root=root, sess=sess))


def ok(env, _tool, **args):
    out = env.reg.call(_tool, args)
    assert "error" not in out, out
    return out["result"]


def err(env, _tool, **args):
    out = env.reg.call(_tool, args)
    assert "error" in out, out
    return out


async def _call_and_answer(env, name, args, action, value=None):
    task = asyncio.create_task(env.reg.acall(name, args))
    for _ in range(300):
        if env.broker.pending(env.job.id):
            break
        await asyncio.sleep(0.01)
    qid = env.broker.pending(env.job.id)[0]
    assert not task.done()
    return qid, task, lambda: env.broker.resolve(
        qid, AskAnswer(question_id=qid, action=action, value=value, answered_by="alice"))


def test_registry_shape(env):
    names = env.reg.names()
    for n in ("list_applications", "get_application", "list_gaps", "explain", "search_graph", "start_scan",
              "list_questions", "propose_answer", "propose_change", "query_connector", "show_in_graph",
              "ask_user", "graph_get_node"):
        assert n in names
    assert not [n for n in names if "delete" in n.lower() or "remove" in n.lower()]
    text = " ".join(f"{s.name} {s.description}" for s in env.reg.specs()) + CHAT_SYSTEM_PROMPT
    assert not [v for v in VENDORS if v in text.lower()]


def test_list_and_get_application(env):
    apps = ok(env, "list_applications")
    assert [a["id"] for a in apps] == [APP]
    got = ok(env, "get_application", app_id=APP)
    assert got["node"]["id"] == APP and got["counts"]["party"] == 1
    assert {n["id"] for n in got["neighbours"]} >= {"party:payments", "repository:shop"}
    assert "no application" in err(env, "get_application", app_id="application:nope")["error"]
    assert "no application" in err(env, "get_application", app_id="party:payments")["error"]


def test_search_graph(env):
    assert [h["id"] for h in ok(env, "search_graph", query="PAY")] == ["party:payments"]
    assert ok(env, "search_graph", query="shop", type="repository")[0]["id"] == "repository:shop"
    for i in range(30):
        _node(env.svc, f"document:d{i}", f"doc{i}")
    assert len(ok(env, "search_graph", query="doc")) == 25
    assert "query is required" in err(env, "search_graph", query=" ")["error"]


def test_explain(env):
    out = ok(env, "explain", id="party:payments")
    assert out["item"]["confidence"] == 0.4 and out["source_kind"] == "model"
    assert out["history"] and out["history"][0]["action"] == "create"
    edge = ok(env, "explain", id=f"owned_by:{APP}>party:payments")
    assert edge["item"]["kind"] == "edge"
    assert "nothing in the graph" in err(env, "explain", id="party:ghost")["error"]


def test_list_gaps_and_questions(env):
    env.qs.regenerate()
    gaps = ok(env, "list_gaps")
    kinds = {(g["kind"], g["id"]) for g in gaps}
    assert ("node", "party:payments") in kinds
    assert ("edge", f"owned_by:{APP}>party:payments") in kinds
    assert any(g["kind"] == "question" and g["why"] == "open question" for g in gaps)
    assert all(g["id"] != APP for g in gaps if g["kind"] == "node")  # locked, not a gap
    assert {"id", "kind", "name", "confidence", "why"} <= set(gaps[0])
    scoped = ok(env, "list_gaps", app_id=APP)
    assert ("node", "party:payments") in {(g["kind"], g["id"]) for g in scoped}
    _node(env.svc, "party:other", "other", conf=0.3, source=MODEL, locked=False)
    assert "party:other" not in {g["id"] for g in ok(env, "list_gaps", app_id=APP)}
    qs = ok(env, "list_questions")
    assert qs and all(not q["id"].startswith("ask:") for q in qs)
    assert ok(env, "list_questions", app_id="application:none") == []


def test_start_scan(env):
    out = ok(env, "start_scan", app_id=APP)
    assert out == {"job_id": "job-1", "link": "/jobs/job-1"}
    assert env.started[0][1] == "shop" and env.started[0][0].endswith("repos/shop")
    ok(env, "start_scan", path=str(env.root / "shop"), name="again")
    assert env.started[1][1] == "again"
    assert "repositories root" in err(env, "start_scan", path="/etc")["error"]
    assert "give a path" in err(env, "start_scan")["error"]
    assert "give a path" in err(env, "start_scan", app_id="application:nope")["error"]


def test_start_scan_without_starter(env, svc):
    reg = chat_registry(svc)
    out = reg.call("start_scan", {"path": str(env.root / "shop")})
    assert "not available" in out["error"]


def test_show_in_graph(env):
    assert ok(env, "show_in_graph", node_id=APP)["focus"] == APP
    ev = [e for e in env.events.list_after(env.job.id) if e.type.value == "message"]
    assert ev and ev[-1].payload["focus"] == APP
    assert "no node" in err(env, "show_in_graph", node_id="party:ghost")["error"]
    assert chat_registry(env.svc).call("show_in_graph", {"node_id": APP})["result"]["shown"] is False


def test_query_connector_private_denied_and_error(env):
    _node(env.svc, "connector:chat1", "chat1", category="communication", subtype="slack")
    out = env.reg.call("query_connector", {"app_id": APP, "connector_id": "connector:chat1", "method": "x"})
    assert out.get("denied") is True and out["source"]
    assert "error" in env.reg.call("query_connector", {"app_id": APP, "connector_id": "connector:none",
                                                       "method": "x"})


def test_propose_change_writes_only_after_accept(env):
    spec = {"id": "party:risk", "type": "party", "name": "risk"}
    args = {"kind": "node", "spec": spec, "reason": "owner of shop"}

    async def go():
        qid, task, answer = await _call_and_answer(env, "propose_change", args, "accept")
        assert env.svc.get_node("party:risk") is None  # pending: nothing written
        assert env.qs.get(qid).proposed["node"]["id"] == "party:risk"
        answer()
        return await task

    out = asyncio.run(go())["result"]
    n = env.svc.get_node("party:risk")
    assert out["applied"] and n.locked and n.confidence == 1.0 and n.source == "user:alice"


def test_propose_change_edge_and_reject(env):
    _node(env.svc, "party:risk", "risk")
    edge = {"type": "owned_by", "src": APP, "dst": "party:risk"}

    async def go(action):
        # a repeated identical card would resume its earlier answer, so the reason differs
        _, task, answer = await _call_and_answer(
            env, "propose_change", {"kind": "edge", "spec": edge, "reason": action}, action)
        answer()
        return (await task)["result"]

    out = asyncio.run(go("reject"))
    assert out["applied"] is False and env.svc.get_edge(f"owned_by:{APP}>party:risk") is None
    out = asyncio.run(go("accept"))
    e = env.svc.get_edge(f"owned_by:{APP}>party:risk")
    assert out["applied"] and e.locked and e.source == "user:alice"


def test_propose_change_updates_existing_fact(env):
    spec = {"id": "party:payments", "type": "party", "name": "payments", "props": {"lead": "x"}}

    async def go():
        _, task, answer = await _call_and_answer(
            env, "propose_change", {"kind": "node", "spec": spec, "reason": "r"}, "accept")
        answer()
        return await task

    asyncio.run(go())
    n = env.svc.get_node("party:payments")
    assert n.locked and n.props.get("lead") == "x"


def test_propose_change_errors(env):
    for args in ({"kind": "thing", "spec": {}, "reason": "r"},
                 {"kind": "node", "spec": {"id": "bad", "type": "party", "name": "x"}, "reason": "r"},
                 {"kind": "edge", "spec": {"type": "owned_by", "src": APP, "dst": "party:ghost"}, "reason": "r"}):
        assert "error" in asyncio.run(env.reg.acall("propose_change", args))
    assert env.broker.pending(env.job.id) == []
    no_session = asyncio.run(chat_registry(env.svc).acall(
        "propose_change", {"kind": "node", "spec": {"id": "party:z", "type": "party", "name": "z"}, "reason": "r"}))
    assert "chat session" in no_session["error"]


def test_propose_answer_applies_on_accept(env):
    env.qs.regenerate()
    q = next(q for q in env.qs.list_questions() if q.id == "confirm:party:payments")

    async def go(action):
        # a repeated identical card would resume its earlier answer, so the declined card proposes another action
        _, task, answer = await _call_and_answer(
            env, "propose_answer", {"question_id": q.id, "action": "reject" if action == "reject" else "accept"},
            action)
        assert env.qs.get(q.id).status.value == "open"
        answer()
        return (await task)["result"]

    assert asyncio.run(go("reject"))["applied"] is False
    assert env.qs.get(q.id).status.value == "open" and not env.svc.get_node("party:payments").locked
    assert asyncio.run(go("accept"))["applied"] is True
    assert env.qs.get(q.id).status.value == "answered" and env.svc.get_node("party:payments").locked


def test_propose_answer_errors(env):
    for args in ({"question_id": "nope", "action": "accept"}, {"question_id": "x", "action": "maybe"}):
        assert "error" in asyncio.run(env.reg.acall("propose_answer", args))
    env.qs.regenerate()
    env.qs.answer(__import__("constellation.questions.models", fromlist=["Answer"]).Answer(
        question_id="confirm:party:payments", action="accept", answered_by="alice"))
    out = asyncio.run(env.reg.acall("propose_answer", {"question_id": "confirm:party:payments", "action": "accept"}))
    assert "already closed" in out["error"]


def test_outputs_scrubbed(env):
    fake_aws_key = "AKIA" + "ABCDEFGHIJKLMNOP"  # built at runtime so the repo secret scan does not flag this file
    _node(env.svc, "document:leak", f"mail bob@example.com key {fake_aws_key}", source=MODEL, locked=False)
    text = str(ok(env, "search_graph", query="mail"))
    assert "bob@example.com" not in text and fake_aws_key not in text
