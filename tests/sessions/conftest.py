import os
import uuid

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations

DB_URL = os.environ.get(
    "ONBOARDING_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test",
)


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def job_id():
    """Unique per test, so shared tables need no truncation; rows are removed afterwards."""
    jid = "t92-" + uuid.uuid4().hex
    yield jid
    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute("DELETE FROM job_events WHERE job_id = %s", (jid,))
        c.execute("DELETE FROM jobs WHERE id = %s OR subject_id = %s", (jid, jid))
