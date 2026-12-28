"""The interfaces a harness runtime and a transcript sink implement."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from constellation.agent.harness.models import Readiness, RunEvent, RunRequest, RunResult


EventCallback = Callable[[RunEvent], Awaitable[None]]


class HarnessRuntime(Protocol):
    name: str
    model_label: str  # names the model in the source of facts it writes: model:<label>:<how>
    blocks_tools: bool  # False: cannot hide `blocked_tools`, so runs that have any are refused

    def readiness(self) -> Readiness: ...

    async def run(self, request: RunRequest, on_event: EventCallback | None = None) -> RunResult: ...


class TranscriptSink(Protocol):
    def append(self, role: str, content: dict[str, Any]) -> None: ...
