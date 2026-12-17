"""Onboarding orchestration. The order of the layers is fixed code; what the agent does inside layer 2
is guided by SKILL.md and not restricted.

Layer 1  deterministic scanners (every scanner that `supports()` the repo, except code-graph adapters),
         incremental, imported through the importer. The scan cache is committed only when all succeed.
Layer 2  the onboarding agent through the agent manager (fuzzy facts only, source `model:<id>:<path>`).
Layer 3  question generation, plus opt-in questions for private sources the agent was denied.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from constellation.agents.models import AgentDef
from constellation.agents.runner import run_agent
from constellation.agents.store import AgentStore
from constellation.graph.models import Edge, EdgeType, Node, NodeType, user_source
from constellation.graph.service import GraphService
from constellation.harness.base import ToolRegistryRuntime, RunTask, SkillRef
from constellation.connectors.scrub import scrub, scrub_obj
from constellation.harness.model_access import ModelAccess, model_access
from constellation.harness.onboarding.ask import SessionContext
from constellation.harness.onboarding.jobs import Job, JobStore, Step
from constellation.harness.privacy import PrivacyGate
from constellation.questions.models import Question
from constellation.questions.service import QuestionService
from constellation.scanners.base import RepoContext
from constellation.scanners.importer import canonical_slug, import_scan
from constellation.scanners.incremental import IncrementalCache, PostgresScanStateStore
from constellation.scanners.registry import ScannerRegistry, discover
from constellation.sessions.models import EventType
from constellation.sessions.recorder import GraphRecorder

SKILL_PATH = Path(__file__).parent / "SKILL.md"
AGENT_KEY = "onboarding-flow"
ADAPTER_PACKAGE = "constellation.scanners.adapters"
NO_CREDS_HINT = "ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL with ANTHROPIC_AUTH_TOKEN, or Bedrock/Vertex variables"
_URL_RE = re.compile(r"^(https://|ssh://|git@)[A-Za-z0-9_.@:/~+-]+$")

ONBOARDING_FLOW = AgentDef(
    id=f"agent:{AGENT_KEY}",
    name="Onboarding (layer 2)",
    description="Infers fuzzy facts for a freshly scanned application: purpose, probable owners, connected sources.",
    system_prompt=(
        "You are the layer-2 onboarding agent of Constellation. Deterministic scanner facts are already in the "
        "graph and are authoritative. Add only fuzzy facts (service purpose, probable owners, connected sources "
        "and connectors) at lower confidence, never invent, and record in the `path` argument of every graph "
        "write how you got the fact. Never read a private source (Slack, chat, session history) without a grant. "
        "Follow the onboarding skill text."
    ),
    skills=[str(SKILL_PATH)],
    max_turns=30,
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
    """`runtime_factory(session) -> ToolRegistryRuntime`, when given, builds the layer-2 runtime per job so its tool
    registry can include `ask_user`; otherwise `runtime` is used as is and the agent cannot ask."""

    def __init__(self, *, graph: GraphService, agents: AgentStore, runtime: ToolRegistryRuntime, jobs: JobStore,
                 scanners: ScannerRegistry | None = None, gate: PrivacyGate | None = None,
                 events: Any = None, broker: Any = None, recorder: Any = None, questions: Any = None,
                 runtime_factory: Callable[[SessionContext], ToolRegistryRuntime] | None = None,
                 access: Callable[[], ModelAccess] = model_access, poll_interval: float = 2.0) -> None:
        self.graph, self.agents, self.runtime, self.jobs = graph, agents, runtime, jobs
        self.scanners = scanners or discover()
        self.gate = gate
        self.db_url = graph.store.database_url
        self.events = events if events is not None else getattr(jobs, "events", None)
        self.broker, self.questions = broker, questions
        self.recorder = recorder if recorder is not None else (
            GraphRecorder(self.db_url, self.events) if self.events is not None else None)
        self.runtime_factory, self.access, self.poll_interval = runtime_factory, access, poll_interval

    # ------------------------------------------------------------------ events and job bookkeeping
    def _emit(self, job_id: str, type_: EventType, payload: dict[str, Any]) -> None:
        if self.events is not None:
            self.events.append(job_id, type_, payload)

    def _record(self, job_id: str) -> None:
        if self.recorder is not None:
            self.recorder.poll(job_id)

    def _persist(self, job: Job) -> None:
        """Save steps and error only: the status belongs to set_status (ask_user and the sweep also change it)."""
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
        if self.gate is not None:  # the user ticked these in the request: opt-in grants by that user
            for src in p.get("private_sources") or []:
                self.gate.store.grant(src, by=p.get("user") or "local")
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
            if s.status == "skipped" and s.error_code == "no_model_credentials":
                parts.append(f"{s.name} skipped: no model credentials (set {NO_CREDS_HINT})")
            elif s.status in ("failed", "skipped"):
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
        await asyncio.to_thread(self._record, job.id)
        self._end(job, s, "failed" if errors else "succeeded", counts, "; ".join(errors) or None)
        return not errors

    def _scan(self, p: dict[str, Any], job_id: str | None = None) -> tuple[dict[str, Any], list[str]]:
        root = Path(p["path"]) if p.get("path") else fetch_checkout(p["repo_url"], p["name"])
        root = root.resolve()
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
        access = self.access()
        if not access.ok:
            msg = scrub(access.message)
            self._emit(job.id, EventType.ERROR, {"code": "no_model_credentials", "message": msg})
            self._emit(job.id, EventType.MESSAGE, {"role": "agent", "text": msg})
            self._end(job, s, "skipped", error=msg, error_code="no_model_credentials")
            return False
        started = now()
        poller = asyncio.create_task(self._poll_loop(job.id)) if self.recorder is not None else None
        try:
            self.agents.insert_def_if_absent(ONBOARDING_FLOW)
            adapters = [x.name for x in self.scanners.list() if is_adapter(x)]
            det = [x.name for x in self.scanners.list() if not is_adapter(x)]
            context: dict[str, Any] = {
                "application_id": p["app_id"], "repository_id": p["repo_id"],
                "checkout": p.get("path") or p.get("repo_url"), "deterministic_scanners": det,
                "optional_adapters": adapters, "layer1": self._step(job, "layer1_scan").counts}
            instruction = (
                f"Onboard application {p['name']!r} (graph id {p['app_id']}, repository {p['repo_id']}). "
                "Layer 1 deterministic scanning is done. Add only fuzzy facts (purpose, probable owners, "
                "connected sources/connectors with scope on the edge) following the onboarding skill. "
                "Write the path you took in `path` on every graph write.")
            if resumed:
                context.update(self._prior_dialogue(job.id))
                instruction += (" This is a resumed session: the questions and answers in `prior_questions` and "
                                "`prior_answers` were already handled. Do not re-ask them; build on the answers.")
            runtime = self.runtime
            if self.runtime_factory is not None:
                runtime = self.runtime_factory(self._session(job.id))
            run = await run_agent(self.agents, runtime, AGENT_KEY, RunTask(instruction=instruction, context=context),
                                  trigger="resume" if resumed else "onboard",
                                  skills=[SkillRef(name="onboarding", path=str(SKILL_PATH))])
        except Exception as exc:
            self._end(job, s, "failed", error=_line(f"{type(exc).__name__}: {exc}"))
            return False
        finally:
            if poller is not None:
                poller.cancel()
                await asyncio.gather(poller, return_exceptions=True)
        await asyncio.to_thread(self._record, job.id)
        text = (run.outcome.get("output") or "").strip() if isinstance(run.outcome, dict) else ""
        if text:
            self._emit(job.id, EventType.MESSAGE, {"role": "agent", "text": scrub(text)[:4000]})
        denied = _denied_sources(run.outcome.get("data", {}))
        job.params["denied_sources"] = sorted(denied | set(self.gate.pending if self.gate else ()))
        counts = {"agent_run_id": run.id, "agent_status": run.status, "turns": run.steps,
                  "cost_usd": run.cost_usd, "denied_sources": job.params["denied_sources"],
                  **await asyncio.to_thread(self._model_writes, started)}
        ok = run.status == "succeeded"
        self._end(job, s, "succeeded" if ok else "failed", counts, None if ok else _line(run.reason or run.status))
        return ok

    async def _poll_loop(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(self.poll_interval)
            try:
                await asyncio.to_thread(self._record, job_id)
            except Exception:  # recording is best effort; the final poll after the agent reports problems
                pass

    def _session(self, job_id: str) -> SessionContext:
        questions = self.questions or QuestionService(self.graph)
        return SessionContext(broker=self.broker, events=self.events, jobs=self.jobs, questions=questions,
                              job_id=job_id)

    def _prior_dialogue(self, job_id: str) -> dict[str, Any]:
        if self.events is None:
            return {"prior_questions": [], "prior_answers": []}
        evs = self.events.list_after(job_id, 0)
        return {"prior_questions": [scrub_obj(e.payload) for e in evs if e.type == EventType.QUESTION],
                "prior_answers": [scrub_obj(e.payload) for e in evs if e.type == EventType.ANSWER]}

    def _model_writes(self, since: datetime) -> dict[str, int]:
        ev = [e for e in self.graph.events(since=since, limit=10000) if e.actor.startswith("model:")]
        edges = {e.target_id for e in ev if e.target_kind == "edge"}
        nodes = {e.target_id for e in ev if e.target_kind == "node"}
        return {"model_nodes": len(nodes), "model_edges": len(edges)}

    # ------------------------------------------------------------------ layer 3
    async def _layer3(self, job: Job) -> bool:
        s = self._begin(job, "layer3_questions")
        denied = job.params.get("denied_sources", [])
        try:
            counts = await asyncio.to_thread(self._questions, denied, job.params["app_id"])
        except Exception as exc:
            self._end(job, s, "failed", error=f"{type(exc).__name__}: {exc}")
            return False
        self._end(job, s, "succeeded", counts)
        return True

    def _questions(self, denied: list[str], app_id: str) -> dict[str, Any]:
        with psycopg.connect(self.db_url, autocommit=True) as conn:  # regenerate() drops open ask_user questions
            asked = conn.execute("SELECT id, group_key, subject_id, text, proposed, confidence, created_at FROM questions"
                                 " WHERE status = 'open' AND id LIKE 'ask:%%'").fetchall()
        open_qs = QuestionService(self.graph).regenerate()
        with psycopg.connect(self.db_url, autocommit=True) as conn:
            for row in asked:
                conn.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence, created_at)"
                             " VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                             (row[0], row[1], row[2], row[3], Jsonb(row[4]), row[5], row[6]))
        # regenerate() drops open questions it did not derive itself, so add opt-in questions afterwards
        grants = [self.gate.pending[src] if self.gate and src in self.gate.pending else _grant_question(src)
                  for src in denied]
        with psycopg.connect(self.db_url, autocommit=True) as conn:
            for q in grants:
                conn.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                             " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                             (q.id, f"{app_id}/privacy", q.subject_id, q.text, Jsonb(q.proposed), q.confidence))
        groups: dict[str, int] = {}
        for q in open_qs:
            groups[q.group] = groups.get(q.group, 0) + 1
        return {"questions": len(open_qs) + len(grants), "privacy_questions": len(grants), "groups": groups}


def _grant_question(source: str) -> Question:
    return Question(id=f"grant:{source}", group="privacy", subject_id=source,
                    text=f"May I read {source.replace('_', ' ')} to help with this application?",
                    proposed={"grant": source}, confidence=0.0)


def _denied_sources(data: dict[str, Any]) -> set[str]:
    """Sources a runtime reported as denied by the privacy gate (stub runtimes list tool calls in data)."""
    return {c["source"] for c in data.get("calls", []) if isinstance(c, dict) and c.get("denied") and c.get("source")}
