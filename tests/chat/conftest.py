"""A chat runner on the test Postgres, with a scripted harness that calls Constellation's tools in-process."""

from __future__ import annotations

import os

import psycopg
import pytest

from constellation.agent.run.store import AgentStore
from constellation.workflows.chat.proposals import ProposalService
from constellation.workflows.chat.runner import ChatRunner
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.workflows.tools.scripted import ScriptedRuntime
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.store import PostgresEventLog
from constellation.workflows.tools.run_tokens import RunTokens
from constellation.workflows.tools.models import ToolServices
from constellation.integrations.vendors.store import VendorStore

DB_URL = os.environ.get("GRAPH_TEST_DATABASE_URL",
                        "postgresql://postgres:constellation_test@127.0.0.1:55442/constellation_test")


@pytest.fixture(scope="session")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def chat_env(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes, proposals, questions, jobs, vendors "
                  "RESTART IDENTITY CASCADE")
    graph = GraphService(PostgresGraphStore(db_url))
    events = PostgresEventLog(db_url)
    jobs = JobStore(db_url, events)
    tokens = RunTokens()
    services = ToolServices(graph=graph, questions=QuestionService(graph), proposals=ProposalService(db_url),
                            vendors=VendorStore(db_url))
    runtime = ScriptedRuntime(tokens, services)
    runner = ChatRunner(graph=graph, jobs=jobs, events=events, runtime=runtime, services=services, tokens=tokens,
                        base_url="http://constellation.test", agents=AgentStore(db_url))
    return {"graph": graph, "events": events, "jobs": jobs, "runtime": runtime, "runner": runner,
            "services": services, "db_url": db_url}
