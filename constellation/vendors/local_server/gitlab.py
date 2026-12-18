"""GitLab through the glab CLI, read-only. glab reads GITLAB_TOKEN and GITLAB_HOST from the environment."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode

TIMEOUT_S = 60
# glab api flags that send a body or change the method: any of them turns a read into a write.
WRITE_FLAGS = ("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input")


class GitLabError(RuntimeError):
    pass


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _glab(args: list[str], host: str | None = None) -> str:
    env = dict(os.environ)
    if host:
        env["GITLAB_HOST"] = host
    try:
        done = subprocess.run(["glab", *args], capture_output=True, text=True, env=env, timeout=TIMEOUT_S)
    except FileNotFoundError as exc:
        raise GitLabError("glab CLI not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitLabError(f"glab timed out after {TIMEOUT_S}s") from exc
    if done.returncode != 0:
        raise GitLabError(f"glab {' '.join(args[:2])} failed ({done.returncode}): {done.stderr.strip()[:500]}")
    return done.stdout


def _get(endpoint: str, params: dict[str, Any] | None = None, host: str | None = None) -> Any:
    query = {k: v for k, v in (params or {}).items() if v is not None}
    if query:
        endpoint += ("&" if "?" in endpoint else "?") + urlencode(query)
    out = _glab(["api", endpoint], host)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out


def _project(project: str) -> str:
    if not project:
        raise GitLabError("project is required (a path like 'group/repo' or a numeric id)")
    return "projects/" + quote(str(project), safe="")


def check() -> dict[str, Any]:
    try:
        user = _get("user")
    except GitLabError as exc:
        return {"ok": False, "error": str(exc)}
    name = user.get("username") if isinstance(user, dict) else None
    return {"ok": bool(name), "user": name}


def repo(project: str, host: str | None = None) -> Any:
    return _get(_project(project), host=host)


def merge_requests(project: str, state: str = "opened", since: datetime | None = None,
                   host: str | None = None) -> Any:
    return _get(f"{_project(project)}/merge_requests", {"state": state, "updated_after": _iso(since) if since else None,
                                                        "order_by": "updated_at", "per_page": 100}, host)


def changes(project: str, since: datetime | None = None, host: str | None = None) -> list[dict[str, Any]]:
    commits = _get(f"{_project(project)}/repository/commits", {"since": _iso(since) if since else None,
                                                                "per_page": 100}, host)
    mrs = merge_requests(project, state="all", since=since, host=host)
    return [{"kind": "commit", **c} for c in commits] + [{"kind": "merge_request", **m} for m in mrs]


def read_file(project: str, path: str, ref: str | None = None, host: str | None = None) -> str:
    return _glab(["api", f"{_project(project)}/repository/files/{quote(path, safe='')}/raw?"
                  + urlencode({"ref": ref or "HEAD"})], host)


def search(project: str, query: str, host: str | None = None) -> Any:
    return _get(f"{_project(project)}/search", {"scope": "blobs", "search": query, "per_page": 50}, host)


def pipelines(project: str, ref: str | None = None, status: str | None = None, host: str | None = None) -> Any:
    return _get(f"{_project(project)}/pipelines", {"ref": ref, "status": status, "per_page": 50}, host)


def deployments(project: str, environment: str | None = None, host: str | None = None) -> Any:
    return _get(f"{_project(project)}/deployments", {"environment": environment, "order_by": "created_at",
                                                     "sort": "desc", "per_page": 50}, host)


def api(endpoint: str, host: str | None = None) -> Any:
    """Any GET on the GitLab REST API, e.g. "projects/123/issues?state=opened"."""
    parts = shlex.split(endpoint or "")
    if len(parts) != 1 or parts[0].startswith("-") or any(p.split("=", 1)[0] in WRITE_FLAGS for p in parts):
        raise GitLabError("api takes one GET endpoint path and no flags")
    return _get(parts[0], host=host)
