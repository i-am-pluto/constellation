"""Onboarding a repository, in three layers run in a fixed order.

Layer 1  deterministic scanners (every scanner that `supports()` the repo, except code-graph adapters),
         incremental, imported through the importer. The scan cache is committed only when all succeed.
Layer 2  one harness run with the onboarding skill (SKILL.md): it reads the checkout and the graph and records
         what the scanners could not tell as model facts (source `model:<id>:<how>`). Questions it creates do
         not pause it.
Layer 3  question generation for gaps, plus a permission question for each private vendor (chat) the run
         had to leave out.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from constellation import links
from constellation.agents.models import AgentDef
from constellation.agents.runner import run_agent
from constellation.agents.store import AgentStore
from constellation.graph.models import Edge, EdgeType, Node, NodeType, user_source
from constellation.graph.service import GraphService
from constellation.harness.base import HarnessRuntime, RunRequest
from constellation.harness.privacy import GraphGrantStore
from constellation.redaction import scrub
from constellation.onboarding.jobs import Job, JobStore, Step
from constellation.questions.models import Question
from constellation.questions.service import QuestionService
from constellation.scanners.base import RepoContext
from constellation.scanners.importer import canonical_slug, import_scan
from constellation.scanners.incremental import IncrementalCache, PostgresScanStateStore
from constellation.scanners.registry import ScannerRegistry, discover
from constellation.sessions.models import EventType
from constellation.sessions.recorder import GraphRecorder
from constellation.tools.run_tokens import RunContext, RunTokens
from constellation.tools.server import ToolServices, run_access
from constellation.vendors.skill_stack import run_assembly

SKILL_PATH = Path(__file__).parent / "SKILL.md"
AGENT_KEY = "onboarding-flow"
ADAPTER_PACKAGE = "constellation.scanners.adapters"
MODEL_ID = "claude"  # in the source of facts the agent records: model:claude:<how>
_URL_RE = re.compile(r"^(https://|ssh://|git@)[A-Za-z0-9_.@:/~+-]+$")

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


def now() -> datetime:
    return datetime.now(timezone.utc)


def validate_repo_url(url: str) -> str:
    if not _URL_RE.match(url) or url.startswith("-"):
        raise ValueError("repo_url must be an https://, ssh:// or git@ url")
    return url


def is_adapter(scanner: Any) -> bool:
    return type(scanner).__module__.startswith(ADAPTER_PACKAGE)


def ids_for(name: str) -> tuple[str, str]:
    slug = canonical_slug(name)
    return f"application:{slug}", f"repository:{slug}"


def check_scan_target(graph: GraphService, *, name: str, path: str) -> None:
    """Refuse a scan that would re-point an onboarded application at a different checkout (the chat agent picks
    the name, and seeding writes it as the person's locked fact)."""
    repo = graph.get_node(ids_for(name)[1])
    known = (repo.props or {}).get("path") if repo else None
    if known and os.path.realpath(known) != os.path.realpath(path):
        raise ValueError(f"{name!r} is already onboarded from {known}; pick another name for {path}")


def seed_graph(graph: GraphService, *, name: str, user: str, path: str | None, repo_url: str | None,
               aliases: list[str]) -> tuple[str, str]:
    """User-named Application (source user:<id>, confidence 1.0, locked), Repository and `contains` edge."""
    app_id, repo_id = ids_for(name)
    src = user_source(user)
    graph.upsert_node(Node(id=app_id, type=NodeType.APPLICATION, name=name, confidence=1.0, source=src,
                           locked=True, props={"aliases": sorted(set(aliases) - {app_id})}), actor=src)
    props = {k: v for k, v in (("path", path), ("remote_url", repo_url)) if v}
    graph.upsert_node(Node(id=repo_id, type=NodeType.REPOSITORY, name=name, props=props, confidence=1.0,
                           source=src, locked=True), actor=src)
    graph.upsert_edge(Edge(type=EdgeType.CONTAINS, src=repo_id, dst=app_id, confidence=1.0, source=src,
                           locked=True), actor=src)
    return app_id, repo_id


def fetch_checkout(repo_url: str, name: str) -> Path:
    """Shallow clone (or fast-forward) into the work dir. Only used for repo_url jobs."""
    base = Path(os.environ.get("CONSTELLATION_WORKDIR") or Path(tempfile.gettempdir()) / "constellation-repos")
    dest = base / canonical_slug(name)
    if (dest / ".git").is_dir():
        subprocess.run(["git", "-C", str(dest), "pull", "--ff-only", "--quiet"], check=True, timeout=600)
    else:
        base.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", "--quiet", "--", validate_repo_url(repo_url), str(dest)],
                       check=True, timeout=600)
    return dest


def fold_candidates(results: list[Any], app_id: str) -> set[str]:
    """Application ids derived by scanners that are the user-named application.

    Scanners derive ids independently (directory name, workload label, ...). A repo onboarded as one
    application folds them into it, unless it is a monorepo: two or more distinct applications that each
    have a deployment stay separate (their ids are kept, contained in the repository by the scanners).
    """
    derived = {n.id for r in results for n in r.nodes if n.type == NodeType.APPLICATION}
    derived.discard(app_id)
    deployed = {e.src for r in results for e in r.edges if e.type == EdgeType.DEPLOYED_AS} & derived
    if len({canonical_slug(i) for i in deployed}) >= 2:
        return set()
    return derived


def _line(text: str) -> str:
    return scrub(" ".join(str(text).split()))[:300]


class Onboarding:
    def __init__(self, *, graph: GraphService, agents: AgentStore, runtime: HarnessRuntime, jobs: JobStore,
                 services: ToolServices, tokens: RunTokens, base_url: str, scanners: ScannerRegistry | None = None,
                 events: Any = None, recorder: Any = None, poll_interval: float = 2.0) -> None:
        self.graph, self.agents, self.runtime, self.jobs = graph, agents, runtime, jobs
        self.services, self.tokens, self.base_url = services, tokens, base_url
        self.scanners = scanners or discover()
        self.db_url = graph.store.database_url
        self.events = events if events is not None else getattr(jobs, "events", None)
        self.recorder = recorder if recorder is not None else (
            GraphRecorder(self.db_url, self.events) if self.events is not None else None)
        self.poll_interval = poll_interval

    # ------------------------------------------------------------------ events and job bookkeeping
    def _emit(self, job_id: str, type_: EventType, payload: dict[str, Any]) -> None:
        if self.events is not None:
            self.events.append(job_id, type_, payload)

    def _record(self, job_id: str) -> None:
        if self.recorder is not None:
            self.recorder.poll(job_id)

    def _persist(self, job: Job) -> None:
        """Save steps and error only: the status belongs to set_status (the restart sweep also changes it)."""
        with psycopg.connect(self.db_url, autocommit=True) as c:
            c.execute("UPDATE jobs SET steps=%s, error=%s, updated_at=now() WHERE id=%s",
                      (Jsonb([s.model_dump(mode="json") for s in job.steps]), job.error, job.id))

    def _step(self, job: Job, name: str) -> Step:
        return next(s for s in job.steps if s.name == name)

    def _begin(self, job: Job, name: str) -> Step:
        s = self._step(job, name)
        s.status, s.started_at, s.finished_at, s.error, s.error_code = "running", now(), None, None, None
        self._persist(job)
        self._emit(job.id, EventType.LAYER, {"name": name, "status": "running", "counts": {}})
        return s

    def _end(self, job: Job, s: Step, status: str, counts: dict[str, Any] | None = None,
             error: str | None = None, error_code: str | None = None) -> None:
        s.status, s.finished_at, s.error, s.error_code = status, now(), error, error_code
        s.counts = {**s.counts, **(counts or {})}
        self._persist(job)
        self._emit(job.id, EventType.LAYER, {"name": s.name, "status": status, "counts": s.counts})
        if status == "failed":
            self._emit(job.id, EventType.ERROR, {"code": f"{s.name}_failed", "message": _line(error or "failed")})

    # ------------------------------------------------------------------ entry points
    async def run(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if job is None or job.status not in ("queued", "running"):
            return
        if job.status == "queued":
            self.jobs.set_status(job_id, "running")
        job.status = "running"
        if self.recorder is not None and hasattr(self.recorder, "mark"):
            self.recorder.mark(job_id)
        p = job.params
        for vendor_id in p.get("private_sources") or []:  # ticked in the request: that person's grant
            GraphGrantStore(self.graph).grant(vendor_id, by=p.get("user") or "local")
        await self._execute(job, resumed=False)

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
        self._persist(job)
        if self.recorder is not None and hasattr(self.recorder, "mark"):
            self.recorder.mark(job_id)
        await self._execute(job, resumed=True)

    async def _execute(self, job: Job, *, resumed: bool) -> None:
        p = job.params
        try:
            if not resumed or self._step(job, "layer1_scan").status in ("pending", "running"):
                await self._layer1(job, p)
            await self._layer2(job, p, resumed=resumed)
            await self._layer3(job)
            self._record(job.id)
        except Exception as exc:  # last resort; layers already catch their own errors
            msg = f"{type(exc).__name__}: {exc}"
            self._emit(job.id, EventType.ERROR, {"code": "orchestrator_failed", "message": _line(msg)})
            self._finish(job, "failed", msg)
            return
        status = self._final_status(job)
        self._finish(job, status, self._summary(job))

    def _finish(self, job: Job, status: str, error: str | None) -> None:
        job.status, job.error = status, error
        self._persist(job)
        try:
            self.jobs.set_status(job.id, status, error=error)
        except ValueError:  # the job was moved elsewhere (for example interrupted); keep that state
            pass

    @staticmethod
    def _final_status(job: Job) -> str:
        steps = job.steps
        if all(s.status == "succeeded" for s in steps):
            return "completed"
        l1 = next(s for s in steps if s.name == "layer1_scan")
        imported = sum(int(l1.counts.get(k) or 0) for k in ("nodes", "edges", "code_facts"))
        if l1.status == "failed" and imported == 0:
            return "failed"
        return "partial" if any(s.status == "succeeded" for s in steps) else "failed"

    @staticmethod
    def _summary(job: Job) -> str | None:
        parts = []
        for s in job.steps:
            if s.status in ("failed", "skipped"):
                parts.append(f"{s.name} {s.status}: {s.error}" if s.error else f"{s.name} {s.status}")
        return "; ".join(parts) or None

    # ------------------------------------------------------------------ layer 1
    async def _layer1(self, job: Job, p: dict[str, Any]) -> bool:
        s = self._begin(job, "layer1_scan")
        try:
            counts, errors = await asyncio.to_thread(self._scan, p, job.id)
        except Exception as exc:
            self._end(job, s, "failed", error=f"{type(exc).__name__}: {exc}")
            return False
        try:
            counts["links"] = await asyncio.to_thread(links.link_calls, self.graph)
        except Exception as exc:  # links are extra: the scan itself stands
            errors.append(f"links: {type(exc).__name__}: {exc}")
        await asyncio.to_thread(self._record, job.id)
        if p.get("checkout"):
            self.jobs.update_params(job.id, checkout=p["checkout"])
        self._end(job, s, "failed" if errors else "succeeded", counts, "; ".join(errors) or None)
        return not errors

    def _scan(self, p: dict[str, Any], job_id: str | None = None) -> tuple[dict[str, Any], list[str]]:
        root = Path(p["path"]) if p.get("path") else fetch_checkout(p["repo_url"], p["name"])
        root = root.resolve()
        p["checkout"] = str(root)
        ctx = RepoContext(root=root, repo_id=p["repo_id"], name=p["name"], remote_url=p.get("repo_url"))
        app_id = p["app_id"]
        aliases = {a: app_id for a in {root.name, *p.get("aliases", [])}}
        selected = [s for s in self.scanners.select(ctx) if not is_adapter(s)]
        counts: dict[str, Any] = {"scanners": {}, "nodes": 0, "edges": 0, "code_facts": 0}
        errors: list[str] = []
        with psycopg.connect(self.db_url, autocommit=True) as conn:
            cache = IncrementalCache(PostgresScanStateStore(conn))
            cs = cache.changed_files(ctx)
            counts.update(first_scan=cs.first_scan, added=len(cs.added), changed=len(cs.changed),
                          deleted=len(cs.deleted))
            if cs.empty:
                cache.discard(cs.scan_id)
                counts["unchanged"] = True
                return counts, errors
            changed = None if cs.first_scan else cs.touched
            results = []
            for sc in selected:
                try:
                    results.append((sc, sc.scan(ctx, changed)))
                except Exception as exc:
                    errors.append(f"{sc.name}: {type(exc).__name__}: {exc}")
                    counts["scanners"][sc.name] = {"error": str(exc)}
            aliases.update({a: app_id for a in fold_candidates([r for _, r in results], app_id)})
            for sc, res in results:
                try:
                    st = import_scan(ctx, sc.name, res, changed, cs.deleted, svc=self.graph, aliases=aliases)
                except Exception as exc:
                    errors.append(f"{sc.name}: {type(exc).__name__}: {exc}")
                    counts["scanners"][sc.name] = {"error": str(exc)}
                    continue
                if job_id is not None:
                    self._record(job_id)
                counts["scanners"][sc.name] = {"nodes": st.nodes, "edges": st.edges,
                                               "code_facts": st.code_facts, "import_errors": len(st.errors)}
                for k in ("nodes", "edges", "code_facts"):
                    counts[k] += getattr(st, k)
            if errors:
                cache.discard(cs.scan_id)  # not committed: the next run re-reports these changes
            else:
                cache.commit(cs.scan_id)
        return counts, errors

    # ------------------------------------------------------------------ layer 2
    async def _layer2(self, job: Job, p: dict[str, Any], *, resumed: bool = False) -> bool:
        s = self._begin(job, "layer2_infer")
        readiness = self.runtime.readiness()
        if not readiness.ok:
            msg = scrub(readiness.message)
            self._emit(job.id, EventType.ERROR, {"code": "harness_not_ready", "message": msg})
            self._emit(job.id, EventType.MESSAGE, {"role": "agent", "text": msg})
            self._end(job, s, "skipped", error=msg, error_code="harness_not_ready")
            return False
        started = now()
        poller = asyncio.create_task(self._poll_loop(job.id)) if self.recorder is not None else None
        checkout = p.get("checkout") or p.get("path")
        context = RunContext(run_id=uuid.uuid4().hex, job_id=job.id, application_id=p["app_id"],
                             repo_root=checkout, may_write_model_facts=True, model_id=MODEL_ID)
        try:
            self.agents.insert_def_if_absent(ONBOARDING_FLOW)
            with run_access(self.tokens, self.base_url, context) as constellation_server:
                assembly = await run_assembly(self.graph, self.services.vendors, context, constellation_server,
                                              granted=GraphGrantStore(self.graph).is_granted)
                request = RunRequest(system_prompt="", prompt=self._instruction(job, p, resumed, assembly),
                                     mcp_servers=assembly.mcp_servers, plugin_dirs=assembly.plugin_dirs,
                                     allowed_tools=assembly.allowed_tools,
                                     disallowed_tools=assembly.disallowed_tools)
                run, result = await run_agent(self.agents, self.runtime, AGENT_KEY, request,
                                              trigger="resume" if resumed else "onboard")
        except Exception as exc:
            self._end(job, s, "failed", error=_line(f"{type(exc).__name__}: {exc}"))
            return False
        finally:
            if poller is not None:
                poller.cancel()
                await asyncio.gather(poller, return_exceptions=True)
        await asyncio.to_thread(self._record, job.id)
        if result.output.strip():
            self._emit(job.id, EventType.MESSAGE, {"role": "agent", "text": scrub(result.output.strip())[:4000]})
        job.params["needs_grant"] = assembly.needs_grant
        self.jobs.update_params(job.id, needs_grant=assembly.needs_grant)
        counts = {"agent_run_id": run.id, "agent_status": run.status, "turns": run.steps,
                  "cost_usd": run.cost_usd, "needs_grant": assembly.needs_grant,
                  **await asyncio.to_thread(self._model_writes, started)}
        ok = run.status == "succeeded"
        self._end(job, s, "succeeded" if ok else "failed", counts, None if ok else _line(run.reason or run.status))
        return ok

    def _instruction(self, job: Job, p: dict[str, Any], resumed: bool, assembly: Any) -> str:
        layer1 = self._step(job, "layer1_scan").counts
        lines = [f"Onboard application {p['name']!r} (graph id {p['app_id']}, repository {p['repo_id']}).",
                 f"The scanners imported {layer1.get('nodes', 0)} nodes and {layer1.get('edges', 0)} edges.",
                 "Read the checkout with list_repo_files and read_repo_file.", "", assembly.prompt_skill_index]
        if resumed:
            earlier = self._earlier_questions(job.id)
            if earlier:
                lines += ["", "This run resumes an earlier one. Questions already asked (do not ask again; build "
                          "on the answers):", *earlier]
        return "\n".join(lines)

    def _earlier_questions(self, job_id: str) -> list[str]:
        with psycopg.connect(self.db_url) as conn:
            rows = conn.execute(
                "SELECT q.text, q.status, a.value FROM questions q LEFT JOIN answers a ON a.question_id = q.id"
                " WHERE q.id LIKE %s ORDER BY q.created_at", (f"ask:{job_id}:%",)).fetchall()
        return [f"- {text} ({status}{': ' + scrub(str(value)) if value is not None else ''})"
                for text, status, value in rows]

    async def _poll_loop(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(self.poll_interval)
            try:
                await asyncio.to_thread(self._record, job_id)
            except Exception:  # recording is best effort; the final poll after the agent reports problems
                pass

    def _model_writes(self, since: datetime) -> dict[str, int]:
        ev = [e for e in self.graph.events(since=since, limit=10000) if e.actor.startswith("model:")]
        edges = {e.target_id for e in ev if e.target_kind == "edge"}
        nodes = {e.target_id for e in ev if e.target_kind == "node"}
        return {"model_nodes": len(nodes), "model_edges": len(edges)}

    # ------------------------------------------------------------------ layer 3
    async def _layer3(self, job: Job) -> bool:
        s = self._begin(job, "layer3_questions")
        needs_grant = job.params.get("needs_grant", [])
        try:
            counts = await asyncio.to_thread(self._questions, needs_grant, job.params["app_id"])
        except Exception as exc:
            self._end(job, s, "failed", error=f"{type(exc).__name__}: {exc}")
            return False
        self._end(job, s, "succeeded", counts)
        return True

    def _questions(self, denied: list[str], app_id: str) -> dict[str, Any]:
        open_qs = QuestionService(self.graph).regenerate()
        grants = [_grant_question(vendor_id, self._vendor_name(vendor_id)) for vendor_id in denied]
        with psycopg.connect(self.db_url, autocommit=True) as conn:
            for q in grants:
                conn.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                             " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                             (q.id, f"{app_id}/privacy", q.subject_id, q.text, Jsonb(q.proposed), q.confidence))
        groups: dict[str, int] = {}
        for q in open_qs:
            groups[q.group] = groups.get(q.group, 0) + 1
        return {"questions": len(open_qs) + len(grants), "privacy_questions": len(grants), "groups": groups}

    def _vendor_name(self, vendor_id: str) -> str:
        if self.services.vendors is None:
            return vendor_id
        try:
            return self.services.vendors.get(vendor_id).name
        except Exception:
            return vendor_id


def _grant_question(vendor_id: str, name: str | None = None) -> Question:
    label = name or vendor_id
    return Question(id=f"grant:{vendor_id}", group="privacy", subject_id=vendor_id,
                    text=f"May agents read conversations in {label} to learn about applications?",
                    proposed={"grant": vendor_id}, confidence=0.0)
