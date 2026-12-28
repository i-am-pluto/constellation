"""What the onboarding routes depend on: the scanners and the job runner."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Request

from constellation.agent.run.dependencies import get_agent_store
from constellation.agent.run.store import AgentStore
from constellation.workflows.chat.dependencies import get_tool_services
from constellation.graph.model.dependencies import get_graph_service
from constellation.graph.model.service import GraphService
from constellation.agent.harness.dependencies import get_harness_runtime
from constellation.workflows.onboarding.ports import SessionRunner
from constellation.workflows.onboarding.session_runner import OnboardingRunner
from constellation.graph.scanners.registry import ScannerRegistry
from constellation.workflows.sessions.dependencies import get_event_log, get_session_jobs
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.tools.dependencies import get_base_url, get_run_tokens
from constellation.workflows.tools.models import ToolServices
from constellation.workflows.tools.run_tokens import RunTokens


def get_scanner_registry() -> ScannerRegistry | None:
    return None  # None = discover()


def get_session_runner(request: Request, graph: GraphService = Depends(get_graph_service),
                       jobs: JobStore = Depends(get_session_jobs),
                       agents: AgentStore = Depends(get_agent_store),
                       runtime: Any = Depends(get_harness_runtime),
                       services: ToolServices = Depends(get_tool_services),
                       tokens: RunTokens = Depends(get_run_tokens),
                       scanners: ScannerRegistry | None = Depends(get_scanner_registry),
                       events: Any = Depends(get_event_log)) -> SessionRunner:
    return OnboardingRunner(graph=graph, agents=agents, runtime=runtime, jobs=jobs, services=services,
                            tokens=tokens, base_url=get_base_url(), scanners=scanners, events=events)
