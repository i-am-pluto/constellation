"""Layer 1: run every deterministic scanner that supports the repository and import what they find.

Code-graph adapters are left out. The scan is incremental and its cache is committed only when every scanner
and import succeeded, so a failed run re-reports the same changes next time.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import psycopg

from constellation.graph.links import service as links
from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.model.service import GraphService
from constellation.workflows.onboarding.job_progress import JobProgress
from constellation.shared.safe_files import validate_repo_url
from constellation.graph.scanners.importer import canonical_slug, import_scan
from constellation.graph.scanners.incremental import IncrementalCache
from constellation.graph.scanners.models import RepoContext
from constellation.graph.scanners.registry import ScannerRegistry
from constellation.graph.scanners.store import PostgresScanStateStore
from constellation.workflows.sessions.jobs import JobStore
from constellation.workflows.sessions.models import Job

ADAPTER_PACKAGE = "constellation.graph.scanners.adapters"


def is_adapter(scanner: Any) -> bool:
    return type(scanner).__module__.startswith(ADAPTER_PACKAGE)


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


def _note_failure(name: str, exc: Exception, counts: dict[str, Any], errors: list[str]) -> None:
    errors.append(f"{name}: {type(exc).__name__}: {exc}")
    counts["scanners"][name] = {"error": str(exc)}


def _repo_context(params: dict[str, Any]) -> RepoContext:
    """The checkout to scan (fetched for repo_url jobs); its path is noted in `params["checkout"]`."""
    path = params.get("path")
    root = Path(path) if path else fetch_checkout(params["repo_url"], params["name"])
    root = root.resolve()
    params["checkout"] = str(root)
    return RepoContext(root=root, repo_id=params["repo_id"], name=params["name"],
                       remote_url=params.get("repo_url"))


def _run_scanners(selected: list[Any], ctx: RepoContext, changed: Any, counts: dict[str, Any],
                  errors: list[str]) -> list[tuple[Any, Any]]:
    results = []
    for scanner in selected:
        try:
            results.append((scanner, scanner.scan(ctx, changed)))
        except Exception as exc:
            _note_failure(scanner.name, exc, counts, errors)
    return results


class ScanLayer:
    def __init__(self, graph: GraphService, scanners: ScannerRegistry, jobs: JobStore,
                 progress: JobProgress) -> None:
        self.graph, self.scanners, self.jobs, self.progress = graph, scanners, jobs, progress
        self.db_url = graph.store.database_url

    async def run(self, job: Job) -> bool:
        params = job.params
        step = self.progress.begin(job, "layer1_scan")
        try:
            counts, errors = await asyncio.to_thread(self.scan, params, job.id)
        except Exception as exc:
            self.progress.end(job, step, "failed", error=f"{type(exc).__name__}: {exc}")
            return False
        await self._link_calls(counts, errors)
        await asyncio.to_thread(self.progress.record_graph_changes, job.id)
        if params.get("checkout"):
            self.jobs.update_params(job.id, checkout=params["checkout"])
        self.progress.end(job, step, "failed" if errors else "succeeded", counts, "; ".join(errors) or None)
        return not errors

    async def _link_calls(self, counts: dict[str, Any], errors: list[str]) -> None:
        try:
            counts["links"] = await asyncio.to_thread(links.link_calls, self.graph)
        except Exception as exc:  # links are extra: the scan itself stands
            errors.append(f"links: {type(exc).__name__}: {exc}")

    def scan(self, params: dict[str, Any], job_id: str | None = None) -> tuple[dict[str, Any], list[str]]:
        """Scan and import the repository described by `params`; returns the step counts and the errors."""
        ctx = _repo_context(params)
        app_id = params["app_id"]
        aliases = {a: app_id for a in {ctx.root.name, *params.get("aliases", [])}}
        selected = [s for s in self.scanners.select(ctx) if not is_adapter(s)]
        counts: dict[str, Any] = {"scanners": {}, "nodes": 0, "edges": 0, "code_facts": 0}
        errors: list[str] = []
        with psycopg.connect(self.db_url, autocommit=True) as conn:
            cache = IncrementalCache(PostgresScanStateStore(conn))
            changes = cache.changed_files(ctx)
            counts.update(first_scan=changes.first_scan, added=len(changes.added), changed=len(changes.changed),
                          deleted=len(changes.deleted))
            if changes.empty:
                cache.discard(changes.scan_id)
                counts["unchanged"] = True
                return counts, errors
            changed = None if changes.first_scan else changes.touched
            results = _run_scanners(selected, ctx, changed, counts, errors)
            aliases.update({a: app_id for a in fold_candidates([r for _, r in results], app_id)})
            self._import_results(ctx, results, changed, changes.deleted, aliases, job_id, counts, errors)
            if errors:
                cache.discard(changes.scan_id)  # not committed: the next run re-reports these changes
            else:
                cache.commit(changes.scan_id)
        return counts, errors

    def _import_results(self, ctx: RepoContext, results: list[tuple[Any, Any]], changed: Any, deleted: Any,
                        aliases: dict[str, str], job_id: str | None, counts: dict[str, Any],
                        errors: list[str]) -> None:
        for scanner, result in results:
            try:
                stats = import_scan(ctx, scanner.name, result, changed, deleted, svc=self.graph, aliases=aliases)
            except Exception as exc:
                _note_failure(scanner.name, exc, counts, errors)
                continue
            if job_id is not None:
                self.progress.record_graph_changes(job_id)
            counts["scanners"][scanner.name] = {"nodes": stats.nodes, "edges": stats.edges,
                                                "code_facts": stats.code_facts, "import_errors": len(stats.errors)}
            for k in ("nodes", "edges", "code_facts"):
                counts[k] += getattr(stats, k)
