"""What the routes need to run an onboarding job."""

from __future__ import annotations

from typing import Protocol


class SessionRunner(Protocol):
    async def run(self, job_id: str) -> None: ...

    async def resume(self, job_id: str) -> None: ...
