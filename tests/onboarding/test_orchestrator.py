"""Onboarding orchestrator: three layers through the harness runtime, non-blocking questions, resume and events."""

from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest

from constellation.agent.run.store import AgentStore
from constellation.workflows.chat.proposals import ProposalService
from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.agent.harness.models import Readiness, RunResult
from constellation.workflows.tools.scripted import ScriptedRuntime
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.onboarding.inference_layer import SKILL_PATH
from constellation.workflows.onboarding.orchestrator import Onboarding
from constellation.workflows.onboarding.seeding import seed_graph
from constellation.workflows.questions.models import Answer, QuestionStatus
from constellation.workflows.questions.service import QuestionService
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.registry import ScannerRegistry
from constellation.workflows.sessions.models import EventType
from constellation.workflows.sessions.recorder import GraphRecorder
from constellation.workflows.sessions.store import PostgresEventLog
from constellation.workflows.tools.run_tokens import RunTokens
from constellation.workflows.tools.models import ToolServices
from constellation.integrations.vendors.models import Vendor
from constellation.integrations.vendors.store import VendorStore


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "checkout"
    (root / "backend").mkdir(parents=True)
    (root / "k8s").mkdir()
    (root / "backend" / "app.py").write_text("def pay():\n    return 1\n")
    (root / "backend" / "requirements.txt").write_text("flask==3.0.0\n")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\nEXPOSE 8080\n")
    (root / "k8s" / "deployment.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: checkout-api\n  namespace: shop\n"
        "  labels:\n    app: checkout-api\nspec:\n  replicas: 2\n  selector:\n    matchLabels:\n"
        "      app: checkout-api\n  template:\n    metadata:\n      labels:\n        app: checkout-api\n"
        "    spec:\n      containers:\n        - name: checkout-api\n          image: registry.example.com/checkout-api:1.0\n")
    (root / "CODEOWNERS").write_text("* @team-payments\n")
    return root


class Stack:
    def __init__(self, svc, db_url):
        self.svc, self.db_url = svc, db_url
        self.events = PostgresEventLog(db_url)
        self.jobs = JobStore(db_url, events=self.events)
        self.agents = AgentStore(db_url)
        self.tokens = RunTokens()
        self.vendors = VendorStore(db_url)
        self.questions = QuestionService(svc)
        self.services = ToolServices(graph=svc, questions=self.questions, proposals=ProposalService(db_url),
                                     vendors=self.vendors)

    def runtime(self, scripts=(), ready=True):
        return ScriptedRuntime(self.tokens, self.services, scripts=[list(s) for s in scripts], ready=ready)

    def onboarding(self, runtime, scanners=None, **kw):
        return Onboarding(graph=self.svc, agents=self.agents, runtime=runtime, jobs=self.jobs,
                          services=self.services, tokens=self.tokens, base_url="http://constellation.test",
                          scanners=scanners, events=self.events, poll_interval=0.05, **kw)

    def job(self, repo, name="checkout", user="alice", **params):
        app_id, repo_id = seed_graph(self.svc, name=name, user=user, path=str(repo), repo_url=None, aliases=[])
        job = self.jobs.create(kind="onboard", subject_id=app_id, params={
            "name": name, "path": str(repo), "repo_url": None, "user": user, "app_id": app_id,
            "repo_id": repo_id, "aliases": [], **params})
        return job, app_id, repo_id


@pytest.fixture
def stack(svc, db_url):
    return Stack(svc, db_url)


def model_scripts(app_id):
    return [[
        ("tool", "record_model_fact", {
            "kind": "node", "how": "read/CODEOWNERS", "confidence": 0.7,
            "spec": {"id": "party:team-payments", "type": "party", "name": "team-payments",
                     "props": {"kind": "team"}}}),
        ("tool", "record_model_fact", {
            "kind": "edge", "how": "read/CODEOWNERS", "confidence": 0.7,
            "spec": {"type": "owned_by", "src": app_id, "dst": "party:team-payments"}}),
        ("delta", "done"),
    ]]


def kinds(events, job_id):
    return [(e.type.value, e.payload) for e in events.list_after(job_id)]


def states(events, job_id):
    return [p["status"] for t, p in kinds(events, job_id) if t == "state"]


def test_completed_path_emits_ordered_events_and_writes_model_facts(stack, repo):
    job, app_id, _ = stack.job(repo)
    runtime = stack.runtime(model_scripts(app_id))
    ob = stack.onboarding(runtime)
    asyncio.run(ob.run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "completed" and done.error is None
    assert [s.status for s in done.steps] == ["succeeded"] * 3
    assert states(stack.events, job.id) == ["running", "completed"]
    evs = kinds(stack.events, job.id)
    layers = [(p["name"], p["status"]) for t, p in evs if t == "layer"]
    assert layers == [("layer1_scan", "running"), ("layer1_scan", "succeeded"),
                      ("layer2_infer", "running"), ("layer2_infer", "succeeded"),
                      ("layer3_questions", "running"), ("layer3_questions", "succeeded")]
    changes = [p for t, p in evs if t == "graph_change"]
    assert any(c["source"] == "model:claude:read/CODEOWNERS" and c["target_id"] == "party:team-payments"
               for c in changes)
    assert any(c["source"].startswith("scanner:") for c in changes)
    assert [p for t, p in evs if t == "message"] == [{"role": "agent", "text": "done"}]
    assert evs[0][1] == {"status": "running"} and evs[-1][1] == {"status": "completed"}
    seqs = [e.seq for e in stack.events.list_after(job.id)]
    assert seqs == list(range(1, len(seqs) + 1))

    own = stack.svc.get_edge(f"owned_by:{app_id}>party:team-payments")
    assert own.source == "model:claude:read/CODEOWNERS" and own.confidence == pytest.approx(0.7)
    l2 = done.steps[1].counts
    assert l2["model_nodes"] >= 1 and l2["model_edges"] >= 1 and l2["agent_status"] == "succeeded"
    request = runtime.requests[0]
    assert ("constellation", "record_model_fact") in request.allowed_tools
    assert ("constellation", "propose_graph_change") not in request.allowed_tools
    assert request.mcp_servers["constellation"]["url"] == "http://constellation.test/mcp"


def test_model_fact_confirmation_capped_and_missing_how_refused(stack, repo):
    job, app_id, _ = stack.job(repo)
    runtime = stack.runtime([[
        ("tool", "record_model_fact", {"kind": "node", "spec": {
            "id": "party:team-payments", "type": "party", "name": "team-payments"}, "how": "read/CODEOWNERS",
            "confidence": 0.99}),
        ("tool", "record_model_fact", {"kind": "node",
                                       "spec": {"id": "document:x", "type": "document", "name": "x"}}),
        ("tool", "record_model_fact", {"kind": "node", "how": "", "spec": {
            "id": "document:y", "type": "document", "name": "y"}}),
    ]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    node = stack.svc.get_node("party:team-payments")
    assert node.confidence == 0.85 and node.source == "model:claude:read/CODEOWNERS"
    assert stack.svc.get_node("document:x") is None
    assert any("how" in str(r) for r in runtime.tool_results)
    assert stack.jobs.get(job.id).status == "completed"


def test_layer2_question_is_non_blocking(stack, repo):
    job, app_id, _ = stack.job(repo)
    node = {"id": "document:checkout-purpose", "type": "document", "name": "purpose",
            "props": {"kind": "summary", "purpose": "Takes payments."}}
    runtime = stack.runtime([[
        ("tool", "create_question", {"text": "Who owns checkout?", "subject_id": app_id,
                                     "proposed": {"node": node}}),
        ("delta", "I asked the person and carried on."),
    ]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "completed"
    assert [s.status for s in done.steps] == ["succeeded"] * 3
    assert all(e.type != EventType.QUESTION for e in stack.events.list_after(job.id))
    open_qs = stack.questions.list_questions(group=f"{app_id}/questions", status=QuestionStatus.OPEN)
    assert [q.id for q in open_qs] == [f"ask:{job.id}:1"]
    assert runtime.tool_results[0]["status"] == "open" and runtime.tool_results[0]["question_id"] == open_qs[0].id

    question, target = stack.questions.answer(Answer(question_id=open_qs[0].id, action="accept",
                                                     answered_by="bob"))
    assert question.status == QuestionStatus.ANSWERED
    written = stack.svc.get_node("document:checkout-purpose")
    assert written.locked and written.source == "user:bob" and written.props["purpose"] == "Takes payments."


def test_open_ask_questions_survive_layer3(stack, repo):
    job, app_id, _ = stack.job(repo)
    q = stack.questions.add_question(scope=job.id, subject_id=app_id, group=f"{app_id}/questions",
                                     text="Who is on call?")
    runtime = stack.runtime([[("delta", "ok")]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    assert stack.questions.get(q.id).status == QuestionStatus.OPEN


def test_reonboarding_is_incremental(stack, repo):
    first, app_id, _ = stack.job(repo)
    second, _, _ = stack.job(repo)
    third, _, _ = stack.job(repo)
    runtime = stack.runtime([[("delta", "one")], [("delta", "two")], [("delta", "three")]])
    ob = stack.onboarding(runtime)
    asyncio.run(ob.run(first.id))
    asyncio.run(ob.run(second.id))
    c2 = stack.jobs.get(second.id).steps[0].counts
    assert c2["unchanged"] is True and c2["nodes"] == 0
    (repo / "backend" / "app.py").write_text("class Checkout:\n    def refund(self):\n        return 2\n")
    asyncio.run(ob.run(third.id))
    c3 = stack.jobs.get(third.id).steps[0].counts
    assert c3["first_scan"] is False and c3["changed"] == 1 and c3["code_facts"] > 0
    assert stack.jobs.get(first.id).status == stack.jobs.get(second.id).status == "completed"
    assert stack.jobs.get(third.id).status == "completed"


def test_failed_scanner_does_not_commit_cache(stack, repo):
    class Boom(Scanner):
        name = "boom"

        def supports(self, ctx):
            return True

        def scan(self, ctx, changed_files=None):
            raise RuntimeError("bad parse")

    job, app_id, _ = stack.job(repo)
    runtime = stack.runtime([[("delta", "still ran")]])
    ob = stack.onboarding(runtime, scanners=ScannerRegistry([Boom()]))
    asyncio.run(ob.run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "failed" and "boom" in (done.error or "")
    assert [s.status for s in done.steps] == ["failed", "succeeded", "succeeded"]
    assert states(stack.events, job.id) == ["running", "failed"]
    with psycopg.connect(stack.db_url) as c:
        assert c.execute("SELECT count(*) FROM scan_state").fetchone()[0] == 0


def test_not_ready_runtime_ends_partial_and_never_calls_run(stack, repo):
    job, app_id, _ = stack.job(repo)
    runtime = stack.runtime(ready=False)
    asyncio.run(stack.onboarding(runtime).run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "partial"
    l1, l2, l3 = done.steps
    assert (l1.status, l2.status, l3.status) == ("succeeded", "skipped", "succeeded")
    assert l2.error_code == "harness_not_ready" and "Claude Code" in (l2.error or "")
    assert done.error.startswith("layer2_infer skipped: ")
    assert runtime.requests == []
    evs = kinds(stack.events, job.id)
    assert any(t == "error" and p["code"] == "harness_not_ready" for t, p in evs)
    assert any(t == "message" and "Claude Code" in p["text"] for t, p in evs)
    assert ("layer2_infer", "skipped") in [(p["name"], p["status"]) for t, p in evs if t == "layer"]


def test_layer3_failure_ends_partial(stack, repo, monkeypatch):
    job, app_id, _ = stack.job(repo)
    runtime = stack.runtime([[("delta", "ok")]])

    def boom(graph, vendors, denied, app_id):
        raise RuntimeError("questions exploded")

    monkeypatch.setattr("constellation.workflows.onboarding.question_layer.generate_questions", boom)
    asyncio.run(stack.onboarding(runtime).run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "partial"
    assert [s.status for s in done.steps] == ["succeeded", "succeeded", "failed"]
    assert "layer3_questions failed: RuntimeError: questions exploded" in (done.error or "")
    evs = kinds(stack.events, job.id)
    assert any(t == "error" and p["code"] == "layer3_questions_failed" for t, p in evs)
    assert "Traceback" not in str(evs)


class RaisingRuntime:
    name = "raising"
    model_label = "claude"

    def readiness(self):
        return Readiness(ok=True, mode="raising", message="ok")

    async def run(self, request, on_event=None):
        raise RuntimeError("sdk down")


def test_agent_failure_ends_partial(stack, repo):
    job, app_id, _ = stack.job(repo)
    asyncio.run(stack.onboarding(RaisingRuntime()).run(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "partial" and [s.status for s in done.steps] == ["succeeded", "failed", "succeeded"]
    assert "layer2_infer failed" in (done.error or "")
    evs = stack.events.list_after(job.id)
    assert [e.seq for e in evs] == list(range(1, len(evs) + 1))


def test_resume_from_interrupted_skips_layer1_and_keeps_question(stack, repo):
    job, app_id, _ = stack.job(repo)
    stack.jobs.set_status(job.id, "running")
    live = stack.jobs.get(job.id)
    asyncio.run(stack.onboarding(RaisingRuntime()).scan_layer.run(live))
    q = stack.questions.add_question(scope=job.id, subject_id=app_id, group=f"{app_id}/questions",
                                     text="Which team owns it?")
    stack.jobs.set_status(job.id, "interrupted")
    runtime = stack.runtime([[("delta", "resumed ok")]])
    ob = stack.onboarding(runtime)
    asyncio.run(ob.resume(job.id))
    done = stack.jobs.get(job.id)
    assert done.status == "completed" and done.error is None
    assert [s.status for s in done.steps] == ["succeeded"] * 3
    states_ = states(stack.events, job.id)
    assert states_ == ["running", "interrupted", "running", "completed"]
    layers = [(p["name"], p["status"]) for t, p in kinds(stack.events, job.id) if t == "layer"]
    assert layers.count(("layer1_scan", "running")) == 1
    assert stack.questions.get(q.id).status == QuestionStatus.OPEN
    assert len(runtime.requests) == 1
    assert "resumes an earlier one" in runtime.requests[0].prompt
    assert "Which team owns it?" in runtime.requests[0].prompt
    with pytest.raises(ValueError):
        asyncio.run(ob.resume(job.id))


def test_resume_refused_when_not_interrupted(stack, repo):
    job, app_id, _ = stack.job(repo)
    with pytest.raises(ValueError):
        asyncio.run(stack.onboarding(stack.runtime()).resume(job.id))


def test_private_sources_granted_at_start(stack, repo):
    from constellation.graph.model.privacy import GraphGrantStore

    job, app_id, _ = stack.job(repo, private_sources=["slack"])
    runtime = stack.runtime([[("delta", "ok")]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    grant_node = stack.svc.get_node("party:user")
    assert "slack" in grant_node.props["private_source_grants"] and grant_node.source == "user:alice"
    assert GraphGrantStore(stack.svc).is_granted("slack")
    assert stack.jobs.get(job.id).status == "completed"


def test_unusable_private_vendor_creates_grant_question(stack, repo):
    from constellation.graph.model.privacy import GraphGrantStore

    stack.vendors.add(Vendor(id="slack", name="Slack", kind="mcp", source="https://x", status="ready",
                             categories=["comms"]))
    job, app_id, _ = stack.job(repo)
    stack.svc.upsert_node(Node(id="connector:slack-billing", type="connector", name="slack billing",
                               props={"vendor_id": "slack"}, confidence=0.9, source="user:alice"), actor="user:alice")
    stack.svc.upsert_edge(Edge(type="notifies_via", src=app_id, dst="connector:slack-billing", confidence=0.9,
                               source="user:alice"), actor="user:alice")
    runtime = stack.runtime([[("delta", "done")]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    job = stack.jobs.get(job.id)
    assert job.status == "completed" and job.params["needs_grant"] == ["slack"]
    q = stack.questions.get("grant:slack")
    assert q.status == QuestionStatus.OPEN and q.subject_id == "slack"
    assert q.proposed == {"grant": "slack"} and "Slack" in q.text
    assert not GraphGrantStore(stack.svc).is_granted("slack")
    stack.questions.answer(Answer(question_id="grant:slack", action="accept", answered_by="alice"))
    assert GraphGrantStore(stack.svc).is_granted("slack")


def test_a_model_fact_cannot_grant_a_private_vendor(stack, repo):
    """Only a person grants access to private sources: a model writing the grant flag must not count."""
    from constellation.graph.model.privacy import GraphGrantStore

    model = "model:claude:README.md"
    stack.svc.upsert_node(Node(id="party:user", type="party", name="user", confidence=0.9, source=model,
                               props={"kind": "person", "private_source_grants": ["slack"]}), actor=model)
    assert not GraphGrantStore(stack.svc).is_granted("slack")


def test_skill_describes_purpose_document_route_and_locked_app_is_untouched(stack, repo):
    skill = Path(SKILL_PATH).read_text()
    assert "record_model_fact" in skill and "documented_in" in skill and "document:<app-slug>-purpose" in skill
    job, app_id, _ = stack.job(repo)
    doc = {"id": "document:checkout-purpose", "type": "document", "name": "purpose",
           "props": {"kind": "summary", "purpose": "Takes payments."}}
    runtime = stack.runtime([[
        ("tool", "record_model_fact", {"kind": "node", "how": "infer", "confidence": 0.6,
                                       "spec": {"id": app_id, "type": "application", "name": "checkout",
                                                "props": {"purpose": "wrong"}}}),
        ("tool", "record_model_fact", {"kind": "node", "how": "read/README.md", "spec": doc}),
        ("tool", "record_model_fact", {"kind": "edge", "how": "read/README.md",
                                       "spec": {"type": "documented_in", "src": app_id,
                                                "dst": "document:checkout-purpose"}}),
    ]])
    asyncio.run(stack.onboarding(runtime).run(job.id))
    assert "purpose" not in stack.svc.get_node(app_id).props
    assert stack.svc.get_node("document:checkout-purpose").props["purpose"] == "Takes payments."
    edge = stack.svc.get_edge(f"documented_in:{app_id}>document:checkout-purpose")
    assert edge is not None and edge.source == "model:claude:read/README.md"


def test_recorder_cursor_reports_only_new_graph_events(stack):
    rec = GraphRecorder(stack.db_url, stack.events)
    job = stack.jobs.create(kind="onboard", subject_id="application:rec", params={})
    seed_graph(stack.svc, name="before", user="alice", path=None, repo_url=None, aliases=[])
    rec.mark(job.id)
    assert rec.poll(job.id) == 0
    seed_graph(stack.svc, name="after", user="alice", path=None, repo_url=None, aliases=[])
    n = rec.poll(job.id)
    assert n >= 3 and rec.poll(job.id) == 0
    changes = [p for t, p in kinds(stack.events, job.id) if t == "graph_change"]
    assert len(changes) == n and {c["target_kind"] for c in changes} == {"node", "edge"}
    assert all(c["action"] == "upsert" and c["source"] == "user:alice" and c["confidence"] == 1.0
               for c in changes)
    assert not any("before" in c["target_id"] for c in changes)


def test_scan_from_chat_cannot_repoint_an_existing_application(svc, tmp_path):
    """The chat agent picks start_scan's name: it must not re-point an onboarded app at another checkout."""
    from constellation.workflows.onboarding.seeding import check_scan_target

    (tmp_path / "pulse").mkdir(); (tmp_path / "hub").mkdir()
    seed_graph(svc, name="hub", user="local", path=str(tmp_path / "hub"), repo_url=None, aliases=[])
    check_scan_target(svc, name="hub", path=str(tmp_path / "hub"))   # a rescan of the same checkout is fine
    check_scan_target(svc, name="pulse", path=str(tmp_path / "pulse"))  # so is a new name
    with pytest.raises(ValueError, match="already"):
        check_scan_target(svc, name="hub", path=str(tmp_path / "pulse"))
