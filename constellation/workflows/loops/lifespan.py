"""Runs the loop scheduler for as long as the app is up."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from fastapi import FastAPI

from constellation.workflows.loops.runner import LoopRunner
from constellation.workflows.loops.scheduler import Scheduler
from constellation.workflows.tools.dependencies import get_base_url


def schedule_loops(app: FastAPI, services: Any, agents: Any, events: Any) -> None:
    """Wrap the app's lifespan so the scheduler starts and stops with it."""
    outer = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a: Any):
        runner = LoopRunner(graph=services.graph, loops=services.loops, runtime=a.state.harness_runtime,
                            services=services, tokens=a.state.run_tokens, base_url=get_base_url(), agents=agents,
                            events=events)
        a.state.scheduler = scheduler = Scheduler(services.loops, runner)
        async with outer(a) as state:
            scheduler.recover()
            task = asyncio.create_task(scheduler.forever())
            try:
                yield state
            finally:
                task.cancel()

    app.router.lifespan_context = lifespan
