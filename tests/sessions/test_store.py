import threading

import psycopg
import pytest
from pydantic import ValidationError

from constellation.graph.model.migrate import MIGRATIONS_DIR
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import EventType
from constellation.workflows.sessions.store import PostgresEventLog


@pytest.fixture
def log(db_url):
    return PostgresEventLog(db_url)


def test_append_assigns_gapless_seq_and_lists(log, job_id):
    for i in range(3):
        ev = log.append(job_id, "message", {"role": "agent", "text": f"m{i}"})
        assert ev.seq == i + 1
    assert log.last_seq(job_id) == 3
    assert [e.seq for e in log.list_after(job_id, 1)] == [2, 3]
    assert [e.seq for e in log.list_after(job_id, 0, limit=2)] == [1, 2]
    assert log.list_after(job_id, 3) == []
    assert log.last_seq(job_id + "-none") == 0


def test_concurrent_appends_have_no_gap_or_duplicate(log, job_id):
    errors = []

    def work():
        try:
            for _ in range(10):
                log.append(job_id, "tool", {"name": "t", "summary": "s"})
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert [e.seq for e in log.list_after(job_id, 0)] == list(range(1, 201))


def test_independent_seq_per_job(log, job_id):
    log.append(job_id, "state", {"status": "running"})
    assert log.append(job_id + "-b", "state", {"status": "running"}).seq == 1
    with psycopg.connect(log.database_url, autocommit=True) as c:
        c.execute("DELETE FROM job_events WHERE job_id = %s", (job_id + "-b",))


def test_rejects_bad_type_and_payload(log, job_id):
    with pytest.raises(ValueError):
        log.append(job_id, "nonsense", {})
    with pytest.raises(ValidationError):
        log.append(job_id, EventType.STATE, {"status": "bogus"})
    with pytest.raises(ValidationError):
        log.append(job_id, EventType.MESSAGE, {"role": "agent", "text": "x", "extra": 1})
    assert log.last_seq(job_id) == 0  # nothing consumed a seq


def test_payload_is_scrubbed_before_insert(log, job_id):
    fake_key = "AKIA" + "ABCDEFGHIJKLMNOP"
    ev = log.append(job_id, "message", {"role": "agent", "text": f"key {fake_key} mail someone@example.org"})
    assert fake_key not in ev.payload["text"] and "someone@example.org" not in ev.payload["text"]
    with psycopg.connect(log.database_url) as c:
        raw = c.execute("SELECT payload::text FROM job_events WHERE job_id=%s", (job_id,)).fetchone()[0]
    assert fake_key not in raw and "someone@example.org" not in raw and "REDACTED" in raw


def test_job_store_status_events_and_errors(db_url, log, job_id):
    js = JobStore(db_url, events=log)
    job = js.create(kind="onboard", subject_id=job_id, params={})
    assert job.status == "queued" and job.steps[0].error_code is None
    js.set_status(job.id, "running")
    out = js.set_status(job.id, "failed", error="boom")
    assert out.status == "failed" and out.error == "boom"
    with pytest.raises(ValueError):
        js.set_status(job.id, "running")  # terminal
    with pytest.raises(ValueError):
        js.set_status(job.id, "nope")
    assert [e.payload["status"] for e in log.list_after(job.id)] == ["running", "failed"]
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("DELETE FROM job_events WHERE job_id=%s", (job.id,))
        c.execute("DELETE FROM jobs WHERE id=%s", (job.id,))


def test_sweep_interrupted(db_url, log, job_id):
    js = JobStore(db_url, events=log)
    mk = lambda: js.create(kind="onboard", subject_id=job_id, params={})  # noqa: E731
    queued, running, running2, done = mk(), mk(), mk(), mk()
    for j in (running, running2, done):
        js.set_status(j.id, "running")
    js.set_status(done.id, "completed")
    swept = js.sweep_interrupted()
    assert {running.id, running2.id} <= set(swept)
    assert queued.id not in swept and done.id not in swept
    assert js.get(running.id).status == js.get(running2.id).status == "interrupted"
    assert js.get(queued.id).status == "queued" and js.get(done.id).status == "completed"
    assert log.list_after(running.id)[-1].payload == {"status": "interrupted"}
    assert js.sweep_interrupted() == []
    js.set_status(running.id, "running")  # interrupted is resumable
    ids = [j.id for j in js.list(application_id=job_id)]
    assert set(ids) == {queued.id, running.id, running2.id, done.id} and len(ids) == 4
    assert len(js.list(application_id=job_id, limit=2)) == 2
    assert js.list(application_id=job_id + "-none") == []
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("DELETE FROM job_events WHERE job_id = ANY(%s)", (ids,))


def test_migration_007_converts_succeeded_rows(db_url, job_id):
    sql = (MIGRATIONS_DIR / "007_sessions.sql").read_text()
    with psycopg.connect(db_url) as c:
        c.execute("ALTER TABLE jobs DROP CONSTRAINT jobs_status_check")
        c.execute("UPDATE jobs SET status='completed' WHERE status='idle'")
        c.execute("INSERT INTO jobs (id, kind, status) VALUES (%s,'onboard','succeeded')", (job_id,))
        c.execute(sql)  # re-applying must be safe and convert old rows
        assert c.execute("SELECT status FROM jobs WHERE id=%s", (job_id,)).fetchone()[0] == "completed"
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("UPDATE jobs SET status='succeeded' WHERE id=%s", (job_id,))
        c.rollback()  # keep the current schema and the test rows out of the database
