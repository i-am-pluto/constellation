"""GitLab source-control plugin, a thin wrapper around the ``glab`` CLI.

Auth, transport and typed methods only. Query recipes live in SKILL.md and scripts/.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.source_control.interface import SourceControl


class GitLabError(RuntimeError):
    pass


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class GitLabPlugin(SubtypePlugin, SourceControl):
    category = "source_control"
    subtype = "gitlab"
    config_schema = {
        "type": "object",
        "properties": {
            "endpoint_ref": {"type": "string", "description": "NAME of the env var holding the GitLab token (not the token)"},
            "scope": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "path 'group/sub/repo' or numeric id"},
                    "host": {"type": "string", "description": "optional GitLab host, e.g. gitlab.example.com"},
                },
                "required": ["project"],
            },
        },
        "required": ["endpoint_ref"],
    }
    timeout = 60

    # -- transport ---------------------------------------------------------------------------
    def _env(self, scope: Scope | None = None) -> dict[str, str]:
        env = dict(os.environ)
        token = os.environ.get(self.endpoint_ref) if self.endpoint_ref else None
        if token:
            env["GITLAB_TOKEN"] = token
        host = (scope or {}).get("host")
        if host:
            env["GITLAB_HOST"] = host
        return env

    def _glab(self, args: list[str], scope: Scope | None = None) -> str:
        try:
            proc = subprocess.run(["glab", *args], capture_output=True, text=True,
                                  env=self._env(scope), timeout=self.timeout)
        except FileNotFoundError as exc:
            raise GitLabError("glab CLI not found on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitLabError(f"glab timed out after {self.timeout}s") from exc
        if proc.returncode != 0:
            raise GitLabError(f"glab {' '.join(args[:2])} failed ({proc.returncode}): {proc.stderr.strip()[:500]}")
        return proc.stdout

    def _api(self, endpoint: str, scope: Scope | None = None, params: dict[str, Any] | None = None) -> Any:
        q = {k: v for k, v in (params or {}).items() if v is not None}
        if q:
            endpoint += ("&" if "?" in endpoint else "?") + urlencode(q)
        out = self._glab(["api", endpoint], scope)
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out

    @staticmethod
    def _project(scope: Scope) -> str:
        project = scope.get("project")
        if not project:
            raise GitLabError("scope.project is required (e.g. 'group/repo')")
        return "projects/" + quote(str(project), safe="")

    # -- plugin contract ---------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        """Check that glab runs and the token authenticates."""
        try:
            user = self._api("user")
        except GitLabError as exc:
            return {"ok": False, "error": str(exc)}
        name = user.get("username") if isinstance(user, dict) else None
        return {"ok": bool(name), "user": name}

    def get_repo(self, scope: Scope) -> dict[str, Any]:
        return self._api(self._project(scope), scope)

    def list_changes(self, scope: Scope, since: datetime | None = None) -> list[dict[str, Any]]:
        base = self._project(scope)
        commits = self._api(f"{base}/repository/commits", scope,
                            {"since": _iso(since) if since else None, "per_page": 100})
        mrs = self.merge_requests(scope, state="all", since=since)
        return ([{"kind": "commit", **c} for c in commits] + [{"kind": "merge_request", **m} for m in mrs])

    def read_file(self, scope: Scope, path: str, ref: str | None = None) -> str:
        out = self._glab(["api", f"{self._project(scope)}/repository/files/{quote(path, safe='')}/raw?"
                          + urlencode({"ref": ref or "HEAD"})], scope)
        return out

    def search(self, scope: Scope, query: str) -> list[dict[str, Any]]:
        return self._api(f"{self._project(scope)}/search", scope, {"scope": "blobs", "search": query, "per_page": 50})

    def merge_requests(self, scope: Scope, state: str = "opened", since: datetime | None = None) -> list[dict[str, Any]]:
        return self._api(f"{self._project(scope)}/merge_requests", scope,
                         {"state": state, "updated_after": _iso(since) if since else None,
                          "order_by": "updated_at", "per_page": 100})

    def pipelines(self, scope: Scope, ref: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        return self._api(f"{self._project(scope)}/pipelines", scope, {"ref": ref, "status": status, "per_page": 50})

    def deployments(self, scope: Scope, environment: str | None = None) -> list[dict[str, Any]]:
        return self._api(f"{self._project(scope)}/deployments", scope,
                         {"environment": environment, "order_by": "created_at", "sort": "desc", "per_page": 50})

    def raw(self, request: dict[str, Any] | list[str]) -> Any:
        """Passthrough to ``glab api``.

        ``request`` is either the argument list after ``glab api`` (e.g. ``["projects/1/issues", "-X", "GET"]``)
        or ``{"args": [...], "scope": {...}}``. No allow-list: use responsibly.
        """
        scope = None
        if isinstance(request, dict):
            args, scope = request.get("args"), request.get("scope")
        else:
            args = request
        if not args or not isinstance(args, (list, tuple)):
            raise GitLabError("raw needs a non-empty argument list for 'glab api'")
        out = self._glab(["api", *[str(a) for a in args]], scope)
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out
