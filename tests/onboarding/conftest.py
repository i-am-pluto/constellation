"""Fixtures for onboarding orchestrator tests: a clean graph per test."""

from __future__ import annotations

import os

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore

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
def svc(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE job_events, run_transcripts, agent_runs, agent_defs, answers, questions,"
                  " proposals, vendors, jobs, scan_state, graph_events, code_facts, edges, nodes"
                  " RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(db_url))
