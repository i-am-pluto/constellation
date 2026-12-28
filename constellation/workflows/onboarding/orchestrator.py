"""Onboarding a repository, in three layers run in a fixed order.

Layer 1  scan_layer.py       deterministic scanners, imported into the graph
Layer 2  inference_layer.py  one harness run with the onboarding skill
Layer 3  question_layer.py   questions for gaps and private vendors

Each layer records its own step (job_progress.py); this file starts, resumes and closes a job.
"""

from __future__ import annotations

from typing import Any

from constellation.agent.run.store import AgentStore
from constellation.graph.model.privacy import GraphGrantStore
from constellation.graph.model.service import GraphService
from constellation.agent.harness.ports import HarnessRuntime
from constellation.workflows.onboarding.inference_layer import InferenceLayer
from constellation.workflows.onboarding.job_progress import JobProgress, failure_summary, final_status, one_line
from constellation.workflows.onboarding.question_layer import QuestionLayer
from constellation.workflows.onboarding.scan_layer import ScanLayer
from constellation.graph.scanners.registry import ScannerRegistry, discover
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import EventType, Job
from constellation.workflows.sessions.recorder import GraphRecorder
from constellation.workflows.tools.models import ToolServices
from constellation.workflows.tools.run_tokens import RunTokens


class Onboarding:
    def __init__(self, *, graph: GraphService, agents: AgentStore, runtime: HarnessRuntime, jobs: JobStore,
                 services: ToolServices, tokens: RunTokens, base_url: str, scanners: ScannerRegistry | None = None,
                 events: Any = None, recorder: Any = None, poll_interval: float = 2.0) -> None:
        self.graph, self.agents, self.runtime, self.jobs = graph, agents, runtime, jobs
        self.services, self.tokens, self.base_url = services, tokens, base_url
        self.scanners = scanners or discover()
        self.events = events if events is not None else getattr(jobs, "events", None)
        if recorder is None and self.events is not None:
            recorder = GraphRecorder(graph.store.database_url, self.events)
        self.progress = JobProgress(jobs, self.events, recorder)
        self.scan_layer = ScanLayer(graph, self.scanners, jobs, self.progress)
        self.inference_layer = InferenceLayer(
            graph=graph, agents=agents, runtime=runtime, jobs=jobs, services=services, tokens=tokens,
            base_url=base_url, progress=self.progress, poll_interval=poll_interval)
        self.question_layer = QuestionLayer(graph, services, self.progress)

    async def run(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job is None or job.status not in ("queued", "running"):
            return
        if job.status == "queued":
            self.jobs.set_status(job_id, "running")
        job.status = "running"
        self.progress.mark_graph_start(job_id)
        self._grant_requested_sources(job.params)
        await self._run_layers(job, resumed=False)

    async def resume(self, job_id: str) -> None:
        """Re-run layers 2 and 3 of an `interrupted` job (layer 1 only if it never finished)."""
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status not in ("interrupted", "running"):  # `running`: the resume route already made the move
            raise ValueError(f"job {job_id} is {job.status}; only an interrupted job can be resumed")
        if job.status == "interrupted":
            self.jobs.set_status(job_id, "running")
        job.status, job.error = "running", None
        self.jobs.save_progress(job)
        self.progress.mark_graph_start(job_id)
        await self._run_layers(job, resumed=True)

    def _grant_requested_sources(self, params: dict[str, Any]) -> None:
        for vendor_id in params.get("private_sources") or []:  # ticked in the request: that person's grant
            GraphGrantStore(self.graph).grant(vendor_id, by=params.get("user") or "local")

    async def _run_layers(self, job: Job, *, resumed: bool) -> None:
        try:
            if not resumed or self.progress.step(job, "layer1_scan").status in ("pending", "running"):
                await self.scan_layer.run(job)
            await self.inference_layer.run(job, resumed=resumed)
            await self.question_layer.run(job)
            self.progress.record_graph_changes(job.id)
        except Exception as exc:  # last resort; layers already catch their own errors
            msg = f"{type(exc).__name__}: {exc}"
            self.progress.emit(job.id, EventType.ERROR, {"code": "orchestrator_failed", "message": one_line(msg)})
            self.progress.finish(job, "failed", msg)
            return
        self.progress.finish(job, final_status(job), failure_summary(job))
