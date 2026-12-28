"""The `start_scan` chat tool's way into onboarding."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException

from constellation.workflows.onboarding.seeding import check_scan_target
from constellation.workflows.onboarding.session_runner import OnboardingRunner
from constellation.workflows.onboarding.start_session import start_session
from constellation.workflows.tools.dependencies import get_base_url


def _scan_name(graph: Any, path: str, name: str | None) -> str:
    """The application name to scan `path` under. ValueError when there is none or it belongs elsewhere."""
    scan_name = (name or Path(path).name).strip()
    if not scan_name:
        raise ValueError("name is required")
    check_scan_target(graph, name=scan_name, path=path)
    return scan_name


def _wait_for_job_id(start: Coroutine[Any, Any, dict[str, str]], loop: asyncio.AbstractEventLoop) -> str:
    """Run `start` on the server's loop from this thread; an HTTP refusal becomes the tool's ValueError."""
    try:
        result = asyncio.run_coroutine_threadsafe(start, loop).result(timeout=15)
    except HTTPException as exc:
        detail = exc.detail
        message = detail.get("message") if isinstance(detail, dict) else str(detail)
        raise ValueError(message) from None
    return result["job_id"]


def start_scan_callback(app: FastAPI, graph: Any, jobs: Any, agents: Any, services: Any, tokens: Any,
                        events: Any) -> Any:
    """A synchronous callback for the `start_scan` chat tool: start an onboarding job in the background."""

    async def _start(scan_name: str, path: str) -> dict[str, str]:
        runtime = getattr(app.state, "harness_runtime", None)
        if runtime is None:
            raise ValueError("no harness runtime configured")
        runner = OnboardingRunner(graph=graph, agents=agents, runtime=runtime, jobs=jobs, services=services,
                                  tokens=tokens, base_url=get_base_url(), events=events)
        return start_session(app, graph=graph, jobs=jobs, runner=runner, name=scan_name,
                             user="local", path=path, repo_url=None)

    def start_scan(path: str, name: str | None = None) -> str:
        scan_name = _scan_name(graph, path, name)
        loop = getattr(app.state, "loop", None)
        if loop is None:
            raise ValueError("the server is not running yet")
        return _wait_for_job_id(_start(scan_name, path), loop)

    return start_scan
