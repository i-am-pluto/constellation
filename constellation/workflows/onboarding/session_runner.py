"""Runs onboarding jobs with the app's shared objects."""

from __future__ import annotations

import inspect
from typing import Any

from constellation.workflows.onboarding.orchestrator import Onboarding


class OnboardingRunner:
    """Runs onboarding jobs through a fresh `Onboarding` object built from the shared dependencies."""

    def __init__(self, **deps: Any) -> None:
        accepted = inspect.signature(Onboarding.__init__).parameters
        self.onboarding = Onboarding(**{k: v for k, v in deps.items() if k in accepted})

    async def run(self, job_id: str) -> None:
        await self.onboarding.run(job_id)

    async def resume(self, job_id: str) -> None:
        await self.onboarding.resume(job_id)
