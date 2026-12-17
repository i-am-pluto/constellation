from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from constellation.api.app import create_app
from constellation.api.routers import pages_jobs
from constellation.harness.onboarding.jobs import Job, Step
from constellation.sessions.models import SessionEvent

T0 = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
SKIP_MSG = "Set one of ANTHROPIC_API_KEY or DEVEX_AI_GATEWAY_TOKEN to enable layer 2."


class FakeEvents:
    def __init__(self, events):
        self.events = events

    def list_after(self, job_id, after=0, limit=None):
        return [e for e in self.events.get(job_id, []) if e.seq > after]


class FakeJobs:
    def __init__(self, jobs=(), events=None, fail=False):
        self.jobs = {j.id: j for j in jobs}
        self.events = FakeEvents(events or {})
        self.fail = fail

    def list(self, application_id=None, limit=50):
        if self.fail:
            raise RuntimeError("db down")
        return list(self.jobs.values())[:limit]

    def get(self, job_id):
        if self.fail:
            raise RuntimeError("db down")
        return self.jobs.get(job_id)


def job(jid, status, layers=("succeeded", "succeeded", "succeeded"), error=None, run_id=None, l2=None):
    steps = [Step(name=n, status=s) for n, s in zip(("layer1_scan", "layer2_infer", "layer3_questions"), layers)]
    steps[0].counts = {"nodes": 12}
    if run_id:
        steps[1].counts = {"agent_run_id": run_id, "turns": 3}
    if l2:
        steps[1].error, steps[1].error_code = l2
    return Job(id=jid, status=status, subject_id="application:sample", steps=steps, error=error,
               created_at=T0, updated_at=T0)


def ev(seq, typ, payload):
    return SessionEvent(seq=seq, type=typ, payload=payload, created_at=T0)


def client(jobs, transcripts=None):
    app = create_app()
    app.dependency_overrides[pages_jobs.get_page_jobs] = lambda: jobs
    reader = None if transcripts is None else (lambda rid: transcripts.get(rid, []))
    app.dependency_overrides[pages_jobs.get_transcript_reader] = lambda: reader
    return TestClient(app)


def row(seq, role, **content):
    return {"seq": seq, "role": role, "content": content, "created_at": T0}


def test_list_newest_and_link():
    c = client(FakeJobs([job("j1", "completed"), job("j2", "waiting_for_user")]))
    h = c.get("/jobs").text
    assert "/jobs/j1" in h and "/jobs/j2" in h and "waiting_for_user" in h and "application:sample" in h


def test_list_empty_and_error():
    r = client(FakeJobs()).get("/jobs")
    assert "No jobs yet" in r.text and "state-empty" in r.text and "Use Onboard an application" in r.text
    r = client(FakeJobs(fail=True)).get("/jobs")
    assert r.status_code == 503 and "Could not load jobs" in r.text and "state-error" in r.text
    assert client(None).get("/jobs").status_code == 503


def test_unknown_id_404_page():
    r = client(FakeJobs()).get("/jobs/nope")
    assert r.status_code == 404 and "Job not found" in r.text and "state-error" in r.text


def test_detail_error_state():
    r = client(FakeJobs(fail=True)).get("/jobs/x")
    assert r.status_code == 503 and "Could not load this job" in r.text


def test_partial_shows_message_layers_and_timeline():
    j = job("j1", "partial", ("succeeded", "skipped", "succeeded"), error="Layer 2 was skipped: no model access.",
            l2=("no_model_credentials", SKIP_MSG))
    events = {"j1": [ev(1, "state", {"status": "running"}),
                     ev(2, "layer", {"name": "layer2_infer", "status": "skipped", "counts": {}}),
                     ev(3, "error", {"code": "no_model_credentials", "message": SKIP_MSG}),
                     ev(4, "state", {"status": "partial"})]}
    h = client(FakeJobs([j], events)).get("/jobs/j1").text
    assert "Layer 2 was skipped: no model access." in h
    assert "layer1_scan" in h and "layer3_questions" in h and "nodes=12" in h and "no_model_credentials" in h
    assert "job is partial" in h and "layer2_infer: skipped" in h
    assert "No agent run: layer 2 was skipped" in h and "hx-get" not in h
    assert "Open in workspace" in h and "/onboard?session=j1" in h
    assert ">Resume<" not in h and "Answer in workspace" not in h


def test_interrupted_has_resume():
    h = client(FakeJobs([job("j1", "interrupted", ("succeeded", "running", "pending"))])).get("/jobs/j1").text
    assert ">Resume<" in h and "/api/sessions/j1/resume" in h


def test_waiting_shows_answer_link():
    h = client(FakeJobs([job("j1", "waiting_for_user", ("succeeded", "running", "pending"))])).get("/jobs/j1").text
    assert "Answer in workspace" in h and "/onboard?session=j1" in h


def test_transcript_loaded_via_fragment_and_escaped():
    j = job("j1", "completed", run_id="run1")
    rows = {"run1": [row(1, "assistant", text="<script>alert(1)</script> hello"),
                     row(2, "tool_use", id="t1", name="read_file", input={"path": "<img src=x onerror=1>"}),
                     row(3, "tool_result", tool_use_id="t1", is_error=False, text="x" * 900)]}
    c = client(FakeJobs([j]), rows)
    page = c.get("/jobs/j1").text
    assert "/fragments/jobs/j1/transcript" in page and "Loading transcript" in page
    h = c.get("/fragments/jobs/j1/transcript").text
    assert "<script>" not in h and "&lt;script&gt;alert(1)&lt;/script&gt;" in h
    assert "<img" not in h and "&lt;img" in h
    assert "tool use: read_file" in h and "show more" in h


def test_transcript_fragment_no_run_and_error_and_empty():
    skipped = job("j1", "partial", ("succeeded", "skipped", "succeeded"))
    h = client(FakeJobs([skipped]), {}).get("/fragments/jobs/j1/transcript").text
    assert "No agent run: layer 2 was skipped" in h
    h = client(FakeJobs([job("j2", "completed", run_id="r2")]), {}).get("/fragments/jobs/j2/transcript").text
    assert "The transcript is empty" in h
    h = client(FakeJobs(fail=True), {}).get("/fragments/jobs/j1/transcript").text
    assert "Could not load the transcript" in h
