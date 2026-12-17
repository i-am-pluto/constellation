"""T98: job states, partial results, events, restart sweep and resume. Stub runtimes only, no model calls."""

import asyncio

import psycopg
import pytest

from constellation.agents.store import AgentStore
from constellation.harness.base import RunResult
from constellation.harness.model_access import ModelAccess, model_access
from constellation.harness.onboarding import orchestrator as orch
from constellation.harness.onboarding.ask import SessionContext
from constellation.harness.onboarding.jobs import JobStore
from constellation.harness.onboarding.orchestrator import Onboarding, seed_graph
from constellation.harness.onboarding.tools import onboarding_registry
from constellation.harness.privacy import PrivacyGate
from constellation.harness.stub import StubRuntime, StubStep
from constellation.scanners.base import Scanner
from constellation.scanners.registry import ScannerRegistry
from constellation.sessions.broker import SessionBroker
from constellation.sessions.models import EventType
from constellation.sessions.recorder import GraphRecorder
from constellation.sessions.store import PostgresEventLog

OK = ModelAccess(True, "anthropic", message="model access: test")
NO_ACCESS = model_access({})  # empty environment: nothing configured


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "demo-svc"
    root.mkdir()
    (root / "Dockerfile").write_text("FROM python:3.12-slim\nEXPOSE 8080\n")
    (root / "CODEOWNERS").write_text("* @team-demo\n")
    (root / "app.py").write_text("def main():\n    return 1\n")
    return root


@pytest.fixture
def stack(svc, db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE job_events")
    events = PostgresEventLog(db_url)
    return svc, events, JobStore(db_url, events), AgentStore(db_url)


def steps(app_id):
    return [StubStep(tool="graph_upsert_node", args={
                "id": "party:team-demo", "type": "party", "name": "team-demo", "props": {"kind": "team"},
                "confidence": 0.7, "path": "read/CODEOWNERS"}),
            StubStep(tool="graph_upsert_edge", args={
                "type": "owned_by", "src": app_id, "dst": "party:team-demo", "confidence": 0.7,
                "path": "read/CODEOWNERS"})]


def make(stack, repo, *, access=OK, runtime=None, scanners=None, **kw):
    svc, events, jobs, agents = stack
    app_id, repo_id = seed_graph(svc, name="demo", user="alice", path=str(repo), repo_url=None, aliases=[])
    job = jobs.create(kind="onboard", subject_id=app_id, params={
        "name": "demo", "path": str(repo), "repo_url": None, "user": "alice", "app_id": app_id,
        "repo_id": repo_id, "aliases": [], **kw.pop("params", {})})
    runtime = runtime or StubRuntime(onboarding_registry(svc, model_id="stub"), steps(app_id))
    ob = Onboarding(graph=svc, agents=agents, runtime=runtime, jobs=jobs, scanners=scanners, access=lambda: access,
                    broker=SessionBroker(), poll_interval=0.05, **kw)
    return ob, job, runtime


def types(events, job_id):
    return [(e.type, e.payload) for e in events.list_after(job_id)]


def states(events, job_id):
    return [p["status"] for t, p in types(events, job_id) if t == EventType.STATE]


def assert_contiguous(events, job_id):
    seqs = [e.seq for e in events.list_after(job_id)]
    assert seqs == list(range(1, len(seqs) + 1)) and seqs


def test_completed_path_emits_ordered_events(stack, repo):
    _, events, jobs, _ = stack
    ob, job, _ = make(stack, repo)
    asyncio.run(ob.run(job.id))
    done = jobs.get(job.id)
    assert done.status == "completed" and done.error is None
    assert [s.status for s in done.steps] == ["succeeded"] * 3
    assert states(events, job.id) == ["running", "completed"]
    evs = types(events, job.id)
    layers = [(p["name"], p["status"]) for t, p in evs if t == EventType.LAYER]
    assert layers == [("layer1_scan", "running"), ("layer1_scan", "succeeded"), ("layer2_infer", "running"),
                      ("layer2_infer", "succeeded"), ("layer3_questions", "running"),
                      ("layer3_questions", "succeeded")]
    changes = [p for t, p in evs if t == EventType.GRAPH_CHANGE]
    assert any(c["source"] == "model:stub:read/CODEOWNERS" and c["target_id"].startswith("owned_by:") for c in changes)
    assert any(c["source"].startswith("scanner:") for c in changes)
    assert [p for t, p in evs if t == EventType.MESSAGE] == [{"role": "agent", "text": "done"}]
    assert evs[0][1] == {"status": "running"} and evs[-1][1] == {"status": "completed"}
    assert_contiguous(events, job.id)


def test_no_model_credentials_ends_partial_with_layers_1_and_3(stack, repo):
    _, events, jobs, _ = stack
    ob, job, runtime = make(stack, repo, access=NO_ACCESS)
    asyncio.run(ob.run(job.id))
    done = jobs.get(job.id)
    l1, l2, l3 = done.steps
    assert done.status == "partial"
    assert (l1.status, l2.status, l3.status) == ("succeeded", "skipped", "succeeded")
    assert l2.error_code == "no_model_credentials" and "ANTHROPIC_API_KEY" in l2.error
    assert done.error.startswith("layer2_infer skipped: no model credentials (set ANTHROPIC_API_KEY")
    assert runtime.calls == []  # no agent call, no cost
    evs = types(events, job.id)
    assert any(t == EventType.ERROR and p["code"] == "no_model_credentials" and "ANTHROPIC_API_KEY" in p["message"]
               for t, p in evs)
    assert any(t == EventType.MESSAGE and "ANTHROPIC_API_KEY" in p["text"] for t, p in evs)
    assert ("layer2_infer", "skipped") in [(p["name"], p["status"]) for t, p in evs if t == EventType.LAYER]
    assert states(events, job.id) == ["running", "partial"]
    assert_contiguous(events, job.id)


def test_layer3_failure_ends_partial(stack, repo, monkeypatch):
    _, events, jobs, _ = stack
    ob, job, _ = make(stack, repo)

    def boom(self, denied, app_id):
        raise RuntimeError("questions exploded")

    monkeypatch.setattr(Onboarding, "_questions", boom)
    asyncio.run(ob.run(job.id))
    done = jobs.get(job.id)
    assert done.status == "partial"
    assert [s.status for s in done.steps] == ["succeeded", "succeeded", "failed"]
    assert "layer3_questions failed: RuntimeError: questions exploded" in done.error
    assert any(t == EventType.ERROR and p["code"] == "layer3_questions_failed" for t, p in types(events, job.id))
    assert "Traceback" not in str(types(events, job.id))


def test_layer1_total_failure_ends_failed(stack, repo):
    _, events, jobs, _ = stack

    class Boom(Scanner):
        name = "boom"

        def supports(self, ctx):
            return True

        def scan(self, ctx, changed_files=None):
            raise RuntimeError("bad parse")

    ob, job, _ = make(stack, repo, scanners=ScannerRegistry([Boom()]))
    asyncio.run(ob.run(job.id))
    done = jobs.get(job.id)
    assert done.status == "failed" and "boom" in done.error
    assert [s.status for s in done.steps] == ["failed", "succeeded", "succeeded"]
    assert states(events, job.id) == ["running", "failed"]


def test_startup_sweep_marks_running_and_waiting_jobs_interrupted(stack):
    _, events, jobs, _ = stack
    running = jobs.create(kind="onboard", subject_id="application:sweep-a", params={})
    waiting = jobs.create(kind="onboard", subject_id="application:sweep-b", params={})
    queued = jobs.create(kind="onboard", subject_id="application:sweep-c", params={})
    jobs.set_status(running.id, "running")
    jobs.set_status(waiting.id, "running")
    jobs.set_status(waiting.id, "waiting_for_user")
    swept = jobs.sweep_interrupted()
    assert {running.id, waiting.id} <= set(swept) and queued.id not in swept
    assert jobs.get(running.id).status == jobs.get(waiting.id).status == "interrupted"
    assert jobs.get(queued.id).status == "queued"
    assert states(events, running.id)[-1] == states(events, waiting.id)[-1] == "interrupted"


def test_create_app_runs_the_sweep_and_shares_broker_and_log(db_url, monkeypatch):
    from constellation.api.app import create_app

    jobs = JobStore(db_url)
    stale = jobs.create(kind="onboard", subject_id="application:sweep-app", params={})
    jobs.set_status(stale.id, "running")
    monkeypatch.setenv("DATABASE_URL", db_url)
    app = create_app()
    assert jobs.get(stale.id).status == "interrupted"
    assert isinstance(app.state.session_broker, SessionBroker)
    assert isinstance(app.state.event_log, PostgresEventLog)
    from fastapi.testclient import TestClient

    r = TestClient(app).get("/", follow_redirects=False)
    assert r.headers["location"] == "/chat"


class Capture:
    """Runtime that records the task it was given."""

    def __init__(self):
        self.tasks = []

    async def run(self, agent_def, task, *, tools=(), skills=()):
        self.tasks.append(task)
        return RunResult(ok=True, output="resumed ok", turns=1, cost_usd=0.0)


def test_restart_sweep_then_resume_completes(stack, repo):
    svc, events, jobs, agents = stack
    ob, job, _ = make(stack, repo)
    # first run is killed in layer 2: the process dies with the job running and a question asked
    asyncio.run(ob._layer1(jobs.get(job.id), job.params)) if False else None
    jobs.set_status(job.id, "running")
    live = jobs.get(job.id)
    asyncio.run(ob._layer1(live, live.params))
    events.append(job.id, EventType.QUESTION, {"question_id": f"ask:{job.id}:1", "kind": "free_text",
                                               "text": "What does demo do?"})
    events.append(job.id, EventType.ANSWER, {"question_id": f"ask:{job.id}:1", "action": "accept",
                                             "value": "takes payments"})
    jobs.set_status(job.id, "waiting_for_user")
    assert job.id in jobs.sweep_interrupted()
    with pytest.raises(ValueError):  # not interrupted -> refused
        asyncio.run(make(stack, repo)[0].resume(make(stack, repo)[1].id))

    cap = Capture()
    ob2 = Onboarding(graph=svc, agents=agents, runtime=cap, jobs=jobs, access=lambda: OK, poll_interval=0.05)
    asyncio.run(ob2.resume(job.id))
    done = jobs.get(job.id)
    assert done.status == "completed" and done.error is None
    assert [s.status for s in done.steps] == ["succeeded"] * 3
    ctx = cap.tasks[0].context
    assert ctx["prior_questions"][0]["question_id"] == f"ask:{job.id}:1"
    assert ctx["prior_answers"][0]["value"] == "takes payments"
    assert "Do not re-ask" in cap.tasks[0].instruction
    st = states(events, job.id)
    assert st == ["running", "waiting_for_user", "interrupted", "running", "completed"]
    layers = [(p["name"], p["status"]) for t, p in types(events, job.id) if t == EventType.LAYER]
    assert layers.count(("layer1_scan", "running")) == 1  # layer 1 not rerun on resume
    assert_contiguous(events, job.id)
    with pytest.raises(ValueError):  # terminal: cannot be resumed again
        asyncio.run(ob2.resume(job.id))


def test_open_ask_questions_survive_layer3(stack, repo):
    svc, _, jobs, _ = stack
    ob, job, _ = make(stack, repo)
    with psycopg.connect(svc.store.database_url, autocommit=True) as c:
        c.execute("INSERT INTO questions (id, group_key, subject_id, text) VALUES (%s,%s,%s,%s)",
                  (f"ask:{job.id}:1", "application:demo/session", "application:demo", "Who owns demo?"))
    asyncio.run(ob.run(job.id))
    with psycopg.connect(svc.store.database_url) as c:
        row = c.execute("SELECT status FROM questions WHERE id = %s", (f"ask:{job.id}:1",)).fetchone()
    assert row == ("open",)


def test_runtime_factory_gets_session_context_and_private_sources_grant(stack, repo):
    svc, events, jobs, agents = stack
    gate = PrivacyGate()
    seen = []
    cap = Capture()

    def factory(session):
        seen.append(session)
        return cap

    ob, job, _ = make(stack, repo, gate=gate, runtime_factory=factory, params={"private_sources": ["slack"]})
    asyncio.run(ob.run(job.id))
    assert gate.store.is_granted("slack") and not gate.store.is_granted("chat")
    (session,) = seen
    assert isinstance(session, SessionContext) and session.job_id == job.id
    assert session.broker is ob.broker and session.events is events and session.jobs is jobs
    assert cap.tasks and jobs.get(job.id).status == "completed"


def test_agent_failure_ends_partial(stack, repo):
    _, events, jobs, _ = stack

    class Failing:
        async def run(self, agent_def, task, *, tools=(), skills=()):
            raise RuntimeError("sdk down")

    ob, job, _ = make(stack, repo, runtime=Failing())
    asyncio.run(ob.run(job.id))
    done = jobs.get(job.id)
    assert done.status == "partial" and [s.status for s in done.steps] == ["succeeded", "failed", "succeeded"]
    assert "layer2_infer failed" in done.error
    assert_contiguous(events, job.id)


def test_recorder_cursor_reports_only_new_graph_events(stack):
    svc, events, jobs, _ = stack
    rec = GraphRecorder(svc.store.database_url, events)
    job = jobs.create(kind="onboard", subject_id="application:rec", params={})
    seed_graph(svc, name="before", user="alice", path=None, repo_url=None, aliases=[])
    rec.mark(job.id)
    assert rec.poll(job.id) == 0
    seed_graph(svc, name="after", user="alice", path=None, repo_url=None, aliases=[])
    n = rec.poll(job.id)
    assert n >= 3 and rec.poll(job.id) == 0
    ch = [p for t, p in types(events, job.id) if t == EventType.GRAPH_CHANGE]
    assert len(ch) == n and {c["target_kind"] for c in ch} == {"node", "edge"}
    assert all(c["action"] == "upsert" and c["source"] == "user:alice" and c["confidence"] == 1.0 for c in ch)
    assert not any("before" in c["target_id"] for c in ch)
