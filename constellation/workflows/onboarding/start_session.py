"""Start an onboarding: check the source, seed the graph, create the job and run it."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from constellation.graph.model.service import GraphService
from constellation.workflows.onboarding.seeding import seed_graph
from constellation.workflows.onboarding.ports import SessionRunner
from constellation.shared.safe_files import validate_repo_url
from constellation.workflows.sessions.background import spawn_session_task
from constellation.workflows.sessions.http_errors import coded_error
from constellation.workflows.sessions.jobs import JobStore


def resolve_repo_path(path: str) -> str:
    """realpath under CONSTELLATION_REPOS_ROOT (read now, default /repos) or 422 path_outside_repos."""
    root = os.path.realpath(os.environ.get("CONSTELLATION_REPOS_ROOT") or "/repos")
    real = os.path.realpath(path)
    if not Path(real).is_relative_to(root):
        raise coded_error(422, "path_outside_repos", "path must be inside the repositories root")
    if not os.path.isdir(real):
        raise coded_error(422, "path_not_directory", "path is not a directory")
    return real


def start_session(app: Any, *, graph: GraphService, jobs: JobStore, runner: SessionRunner, name: str, user: str,
                  path: str | None, repo_url: str | None, private_sources: list[str] | None = None) -> dict[str, str]:
    if path:
        path = resolve_repo_path(path)
    else:
        try:
            validate_repo_url(repo_url or "")
        except ValueError as e:
            raise coded_error(422, "invalid_repo_url", str(e))
    aliases = [Path(path).name] if path else []
    if repo_url:
        aliases.append(repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git"))
    app_id, repo_id = seed_graph(graph, name=name, user=user, path=path, repo_url=repo_url, aliases=aliases)
    params: dict[str, Any] = {"name": name, "path": path, "repo_url": repo_url, "user": user, "app_id": app_id,
                              "repo_id": repo_id, "aliases": aliases}
    if private_sources:
        params["private_sources"] = list(private_sources)
    job = jobs.create(kind="onboard", subject_id=app_id, params=params)
    spawn_session_task(app, job.id, jobs, runner.run)
    return {"job_id": job.id, "application_id": app_id, "repository_id": repo_id}
