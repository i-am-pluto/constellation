"""The chat runner and the services the MCP tools use."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request

from constellation.agent.run.dependencies import get_agent_store
from constellation.agent.run.store import AgentStore
from constellation.workflows.chat.proposals import ProposalService
from constellation.workflows.chat.runner import ChatRunner
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService
from constellation.agent.harness.dependencies import get_harness_runtime
from constellation.workflows.questions.service import QuestionService
from constellation.workflows.sessions.dependencies import get_event_log, get_session_jobs
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.tools.dependencies import get_base_url, get_run_tokens
from constellation.workflows.tools.models import ToolServices
from constellation.workflows.tools.run_tokens import RunTokens
from constellation.integrations.vendors.store import VendorStore


def get_tool_services(request: Request, graph: GraphService = Depends(get_graph_service)) -> ToolServices:
    """The services the MCP tools use; shared with the `/mcp` server mounted by the app."""
    shared = getattr(request.app.state, "tool_services", None)
    if shared is not None:
        return shared
    url = graph.store.database_url
    shared = ToolServices(graph=graph, questions=QuestionService(graph), proposals=ProposalService(url),
                          vendors=VendorStore(url))
    request.app.state.tool_services = shared
    return shared


def get_chat_runner(graph: GraphService = Depends(get_graph_service), jobs: JobStore = Depends(get_session_jobs),
                    agents: AgentStore = Depends(get_agent_store),
                    runtime: Any = Depends(get_harness_runtime), events: Any = Depends(get_event_log),
                    services: ToolServices = Depends(get_tool_services),
                    tokens: RunTokens = Depends(get_run_tokens)) -> ChatRunner:
    return ChatRunner(graph=graph, jobs=jobs, events=events, runtime=runtime, services=services, tokens=tokens,
                      base_url=get_base_url(), agents=agents)
