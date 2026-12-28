"""Layer 2: one harness run with the onboarding skill (SKILL.md).

The agent reads the checkout and the graph and records what the scanners could not tell as model facts
(source `model:<id>:<how>`). Questions it creates do not pause it.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from constellation.agents.runs.models import AgentDef
from constellation.agents.runs.runner import run_agent
from constellation.agents.runs.store import AgentStore
from constellation.graph.model.privacy import GraphGrantStore
from constellation.graph.model.service import GraphService
from constellation.harness.runtime.models import RunRequest
from constellation.harness.runtime.ports import HarnessRuntime
from constellation.agents.onboarding.job_progress import JobProgress, now, one_line
from constellation.agents.questions.service import QuestionService
from constellation.shared.redaction import scrub
from constellation.agents.sessions.jobs import JobStore
from constellation.agents.sessions.models import EventType, Job, Step
from constellation.agents.tools.assembly import run_assembly
from constellation.agents.tools.models import RunContext, ToolServices
from constellation.agents.tools.run_tokens import RunTokens
from constellation.agents.tools.server import run_access

SKILL_PATH = Path(__file__).parent / "SKILL.md"
AGENT_KEY = "onboarding-flow"
MODEL_ID = "claude"  # in the source of facts the agent records: model:claude:<how>

ONBOARDING_FLOW = AgentDef(
    id=f"agent:{AGENT_KEY}",
    name="Onboarding (layer 2)",
    description="Finds what the scanners could not: purpose, probable owners, connected tools and where the "
                "application lives in each.",
    system_prompt=(
        "You are the onboarding agent of Constellation, a graph of an organisation's applications and the tools "
        "they connect to. Deterministic scanner facts are already in the graph and are authoritative. Follow the "
        "onboarding skill below.\n\n" + SKILL_PATH.read_text()),
    max_turns=40,
    max_budget_usd=3.0,
)


async def _cancel(task: asyncio.Task | None) -> None:
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class InferenceLayer:
    def __init__(self, *, graph: GraphService, agents: AgentStore, runtime: HarnessRuntime, jobs: JobStore,
                 services: ToolServices, tokens: RunTokens, base_url: str, progress: JobProgress,
                 poll_interval: float) -> None:
        self.graph, self.agents, self.runtime, self.jobs = graph, agents, runtime, jobs
        self.services, self.tokens, self.base_url = services, tokens, base_url
        self.progress, self.poll_interval = progress, poll_interval

    async def run(self, job: Job, *, resumed: bool = False) -> bool:
        step = self.progress.begin(job, "layer2_infer")
        readiness = self.runtime.readiness()
        if not readiness.ok:
            self._skip_harness_not_ready(job, step, readiness.message)
            return False
        started = now()
        poller = (asyncio.create_task(self._poll_graph_changes(job.id))
                  if self.progress.recorder is not None else None)
        context = self._run_context(job)
        try:
            run, result, needs_grant = await self._run_onboarding_agent(job, context, resumed)
        except Exception as exc:
            self.progress.end(job, step, "failed", error=one_line(f"{type(exc).__name__}: {exc}"))
            return False
        finally:
            await _cancel(poller)
        await asyncio.to_thread(self.progress.record_graph_changes, job.id)
        self._publish_reply(job.id, result.output)
        job.params["needs_grant"] = needs_grant
        self.jobs.update_params(job.id, needs_grant=needs_grant)
        return await self._close_step(job, step, run, needs_grant, started)

    def _skip_harness_not_ready(self, job: Job, step: Step, message: str) -> None:
        msg = scrub(message)
        self.progress.emit(job.id, EventType.ERROR, {"code": "harness_not_ready", "message": msg})
        self.progress.emit(job.id, EventType.MESSAGE, {"role": "agent", "text": msg})
        self.progress.end(job, step, "skipped", error=msg, error_code="harness_not_ready")

    def _run_context(self, job: Job) -> RunContext:
        params = job.params
        checkout = params.get("checkout") or params.get("path")
        return RunContext(run_id=uuid.uuid4().hex, job_id=job.id, application_id=params["app_id"],
                          repo_root=checkout, may_write_model_facts=True, model_id=MODEL_ID)

    async def _run_onboarding_agent(self, job: Job, context: RunContext, resumed: bool) -> tuple[Any, Any, list[str]]:
        """The agent run and its result, plus the private vendors the run had to leave out."""
        self.agents.insert_def_if_absent(ONBOARDING_FLOW)
        with run_access(self.tokens, self.base_url, context) as constellation_server:
            assembly = await run_assembly(self.graph, self.services.vendors, context, constellation_server,
                                          granted=GraphGrantStore(self.graph).is_granted)
            request = RunRequest(system_prompt="", prompt=self._instruction(job, resumed, assembly),
                                 mcp_servers=assembly.mcp_servers, plugin_dirs=assembly.plugin_dirs,
                                 allowed_tools=assembly.allowed_tools,
                                 disallowed_tools=assembly.disallowed_tools)
            run, result = await run_agent(self.agents, self.runtime, AGENT_KEY, request,
                                          trigger="resume" if resumed else "onboard")
        return run, result, assembly.needs_grant

    def _instruction(self, job: Job, resumed: bool, assembly: Any) -> str:
        params = job.params
        scanned = self.progress.step(job, "layer1_scan").counts
        lines = [f"Onboard application {params['name']!r} (graph id {params['app_id']}, "
                 f"repository {params['repo_id']}).",
                 f"The scanners imported {scanned.get('nodes', 0)} nodes and {scanned.get('edges', 0)} edges.",
                 "Read the checkout with list_repo_files and read_repo_file.", "", assembly.prompt_skill_index]
        if resumed:
            earlier = self._earlier_questions(job.id)
            if earlier:
                lines += ["", "This run resumes an earlier one. Questions already asked (do not ask again; build "
                          "on the answers):", *earlier]
        return "\n".join(lines)

    def _earlier_questions(self, job_id: str) -> list[str]:
        return [f"- {q.text} ({q.status.value}{': ' + scrub(str(value)) if value is not None else ''})"
                for q, value in QuestionService(self.graph).asked_in(job_id)]

    async def _poll_graph_changes(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(self.poll_interval)
            try:
                await asyncio.to_thread(self.progress.record_graph_changes, job_id)
            except Exception:  # recording is best effort; the final poll after the agent reports problems
                pass

    def _publish_reply(self, job_id: str, output: str) -> None:
        if output.strip():
            self.progress.emit(job_id, EventType.MESSAGE, {"role": "agent", "text": scrub(output.strip())[:4000]})

    async def _close_step(self, job: Job, step: Step, run: Any, needs_grant: list[str],
                          started: datetime) -> bool:
        counts = {"agent_run_id": run.id, "agent_status": run.status, "turns": run.steps,
                  "cost_usd": run.cost_usd, "needs_grant": needs_grant,
                  **await asyncio.to_thread(self._count_model_writes, started)}
        ok = run.status == "succeeded"
        self.progress.end(job, step, "succeeded" if ok else "failed", counts,
                          None if ok else one_line(run.reason or run.status))
        return ok

    def _count_model_writes(self, since: datetime) -> dict[str, int]:
        written = [e for e in self.graph.events(since=since, limit=10000) if e.actor.startswith("model:")]
        edges = {e.target_id for e in written if e.target_kind == "edge"}
        nodes = {e.target_id for e in written if e.target_kind == "node"}
        return {"model_nodes": len(nodes), "model_edges": len(edges)}
