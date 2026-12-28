"""Build the app's shared services and put them on `app.state`."""

from __future__ import annotations

from fastapi import FastAPI

from constellation.agents.runs.builtin import ensure_builtins
from constellation.agents.runs.store import AgentStore
from constellation.agents.chat.proposals import ProposalService
from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.harness.runtime.select import runtime_from_env
from constellation.agents.loops.lifespan import schedule_loops
from constellation.agents.loops.store import LoopStore
from constellation.agents.onboarding.chat_scan import start_scan_callback
from constellation.agents.questions.service import QuestionService
from constellation.agents.sessions.jobs import JobStore
from constellation.agents.sessions.store import PostgresEventLog
from constellation.agents.tools.models import ToolServices
from constellation.agents.tools.run_tokens import RunTokens
from constellation.agents.tools.server import mount_tools
from constellation.harness.vendors.store import VendorStore


def wire_runtime(app: FastAPI) -> None:
    """What every app has, with or without a database."""
    app.state.harness_runtime = runtime_from_env()
    app.state.run_tokens = RunTokens()


def wire_services(app: FastAPI, url: str) -> None:
    """Migrate the database, then one of each service: graph, jobs, tools, loops."""
    run_migrations(url)
    graph = GraphService(PostgresGraphStore(url))
    events = PostgresEventLog(url)
    jobs = JobStore(url, events=events)
    jobs.sweep_interrupted()  # jobs left running by a dead process
    agents = AgentStore(url)
    ensure_builtins(agents)
    services = _tool_services(url, graph)
    services.start_scan = start_scan_callback(app, graph, jobs, agents, services, app.state.run_tokens, events)

    app.state.graph_service = graph
    app.state.event_log = events
    app.state.jobs = jobs
    app.state.agents = agents
    app.state.questions = services.questions
    app.state.proposals = services.proposals
    app.state.vendors = services.vendors
    app.state.tool_services = services
    mount_tools(app, services, app.state.run_tokens)
    schedule_loops(app, services, agents, events)


def _tool_services(url: str, graph: GraphService) -> ToolServices:
    services = ToolServices(graph=graph, questions=QuestionService(graph), proposals=ProposalService(url),
                            vendors=VendorStore(url))
    services.loops = LoopStore(url)
    return services
