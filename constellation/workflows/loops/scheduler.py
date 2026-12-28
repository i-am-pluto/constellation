"""Starts due loops. One loop runs at a time, in this process; missed runs happen once."""

from __future__ import annotations

import asyncio
import logging

from constellation.workflows.loops.runner import LoopRunner
from constellation.workflows.loops.models import Loop
from constellation.workflows.loops.store import LoopStore

TICK_SECONDS = 60
log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, loops: LoopStore, runner: LoopRunner) -> None:
        self.loops, self.runner = loops, runner
        self._one_at_a_time = asyncio.Lock()
        self._manual: set[asyncio.Task] = set()

    def recover(self) -> None:
        self.loops.recover()
        self.runner.agents.fail_running(trigger="schedule", reason="cut off by a restart")

    async def forever(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self.tick()
            except Exception:  # a database hiccup must not stop the schedule
                log.exception("scheduler tick failed")

    async def tick(self) -> None:
        for due in self.loops.due():
            async with self._one_at_a_time:
                # claimed only once it can start: a loop waiting its turn stays due, not "running"
                if (loop := self.loops.claim(due.id, only_if_due=True)) is not None:
                    await self._run(loop)

    def run_now(self, loop_id: str) -> bool:
        """Start a loop in the background whatever its schedule says. False when it is already running."""
        loop = self.loops.claim(loop_id)
        if loop is None:
            return False

        async def queued() -> None:
            async with self._one_at_a_time:
                await self._run(loop)

        task = asyncio.create_task(queued())
        self._manual.add(task)
        task.add_done_callback(self._manual.discard)
        return True

    async def _run(self, loop: Loop) -> None:
        status = "failed"
        try:
            status = await self.runner.run(loop)
        except Exception:
            log.exception("loop %s failed", loop.id)
        finally:
            self.loops.finish(loop.id, status)
