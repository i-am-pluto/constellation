"""Jira plugin for the task_tracking category, over the remote Atlassian MCP server (login of Claude Code).

Transport and token handling live in constellation.connectors.mcp_remote; this file maps typed methods to
MCP tools. No token fields: the stored login is read at call time. Query recipes live in SKILL.md.
`endpoint_ref` is the NAME of an env var holding the MCP URL (default: the Atlassian URL).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.task_tracking.interface import ConfirmationRequired, TaskTracking
from constellation.connectors.mcp_remote import McpRemote, Unavailable

DEFAULT_URL = "https://mcp.atlassian.com/v2/mcp"
SERVER_PREFIX = "plugin:atlassian:atlassian"
READ_TOOLS = frozenset({"getAccessibleAtlassianResources", "searchJiraIssuesUsingJql", "getJiraIssue",
                        "listJiraIssueComments"})
WRITE_TOOLS = frozenset({"createJiraIssue", "editJiraIssue", "addOrEditJiraIssueComment", "transitionJiraIssue"})
SEARCH_FIELDS = ["summary", "status", "assignee", "issuetype", "priority", "updated", "labels"]


class JiraPlugin(SubtypePlugin, TaskTracking):
    category = "task_tracking"
    subtype = "jira"
    config_schema = {
        "type": "object",
        "properties": {"endpoint_ref": {"type": "string",
                                        "description": "NAME of an env var holding the MCP URL (default Atlassian URL)"}},
        "required": ["endpoint_ref"],
    }
    scope_keys = ("project", "board", "default_jql", "cloud_id")

    def __init__(self, endpoint_ref: str, client: Any = None) -> None:
        super().__init__(endpoint_ref)
        url = os.environ.get(endpoint_ref) or DEFAULT_URL
        self._client = client or McpRemote(SERVER_PREFIX, url=url, allowed_tools=READ_TOOLS | WRITE_TOOLS)
        self._cloud_id: str | None = None

    # -- transport ------------------------------------------------------------------------
    def _call(self, tool: str, args: dict[str, Any] | None = None, *, write: bool = False,
              confirm: bool = False) -> Any:
        if tool in WRITE_TOOLS or write:
            if tool not in WRITE_TOOLS:
                raise PermissionError(f"tool {tool!r} is not an allowed write tool")
            if confirm is not True:
                raise ConfirmationRequired(f"{tool} is a write; pass confirm=True")
        elif tool not in READ_TOOLS:
            raise PermissionError(f"tool {tool!r} is not in the read allowlist")
        return self._parse(self._client.call(tool, args or {}))

    @staticmethod
    def _parse(content: list[Any]) -> Any:
        text = "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
        if not text.strip():
            return None
        try:
            data = json.loads(text)
        except ValueError:
            return text
        return data["data"] if isinstance(data, dict) and set(data) == {"data"} else data

    def _cloud(self, scope: Scope | None = None) -> str:
        if scope and scope.get("cloud_id"):
            return str(scope["cloud_id"])
        if not self._cloud_id:
            res = (self._call("getAccessibleAtlassianResources") or {}).get("resources") or []
            if not res:
                raise Unavailable("no accessible Atlassian site for this login")
            self._cloud_id = res[0]["cloudId"]
        return self._cloud_id

    # -- verify ---------------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        try:
            cloud = self._cloud()
            return {"ok": True, "sites": 1, "cloud_id_set": bool(cloud)}
        except Exception as exc:  # report, do not raise
            return {"ok": False, "error": str(exc)[:200]}

    # -- category methods -----------------------------------------------------------------
    def search(self, scope: Scope, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """`query` is JQL. If scope has a project and the JQL does not mention one, it is added."""
        jql = query.strip()
        project = scope.get("project")
        if project and not re.search(r"(?i)\bproject\b", jql):
            order = re.search(r"(?i)\border\s+by\b", jql)
            head, tail = (jql[:order.start()], jql[order.start():]) if order else (jql, "")
            head = f"project = {project}" + (f" AND ({head.strip()})" if head.strip() else "")
            jql = f"{head} {tail}".strip()
        cloud, out, token = self._cloud(scope), [], None
        while len(out) < limit:
            args: dict[str, Any] = {"cloudId": cloud, "jql": jql, "maxResults": min(limit - len(out), 100),
                                    "fields": SEARCH_FIELDS}
            if token:
                args["nextPageToken"] = token
            data = self._call("searchJiraIssuesUsingJql", args) or {}
            out += [self._brief(i) for i in data.get("issues", [])]
            token = data.get("nextPageToken")
            if data.get("isLast", True) or not token:
                break
        return out[:limit]

    def get(self, scope: Scope, key: str) -> dict[str, Any]:
        issue = self._call("getJiraIssue", {"cloudId": self._cloud(scope), "issueIdOrKey": key}) or {}
        out = self._brief(issue)
        out["description"] = (issue.get("fields") or {}).get("description") or ""
        out["labels"] = (issue.get("fields") or {}).get("labels") or []
        return out

    def create(self, scope: Scope, title: str, body: str = "", *, confirm: bool = False, **fields: Any) -> dict[str, Any]:
        self._need_confirm(confirm, "create")
        project = fields.pop("project", None) or scope.get("project")
        if not project:
            raise ValueError("no project in scope or fields")
        args = {"cloudId": self._cloud(scope), "projectKey": project, "summary": title,
                "issueType": fields.pop("issue_type", "Task"), **fields}
        if body:
            args["description"] = body
        res = self._call("createJiraIssue", args, confirm=True)
        return res if isinstance(res, dict) else {"result": res}

    def update(self, scope: Scope, key: str, *, confirm: bool = False, **fields: Any) -> dict[str, Any]:
        """Fields are passed to editJiraIssue as given (e.g. fields=[{"name": "Summary", "value": "x"}])."""
        self._need_confirm(confirm, "update")
        self._call("editJiraIssue", {"cloudId": self._cloud(scope), "issueIdOrKey": key, **fields}, confirm=True)
        return {"key": key, "updated": sorted(fields)}

    def comment(self, scope: Scope, key: str, body: str, *, confirm: bool = False) -> dict[str, Any]:
        self._need_confirm(confirm, "comment")
        res = self._call("addOrEditJiraIssueComment", {"cloudId": self._cloud(scope), "issueIdOrKey": key,
                                                       "commentBody": body}, confirm=True)
        return {"key": key, **(res if isinstance(res, dict) else {"result": res})}

    def raw(self, request: dict[str, Any]) -> Any:
        """request = {tool, args?, confirm?}. Any allowlisted MCP tool; write tools need confirm=True."""
        tool = request["tool"]
        if tool in WRITE_TOOLS:
            self._need_confirm(request.get("confirm", False), tool)
        args = dict(request.get("args") or {})
        if tool != "getAccessibleAtlassianResources":
            args.setdefault("cloudId", self._cloud())
        return self._call(tool, args, confirm=request.get("confirm", False))

    @staticmethod
    def _need_confirm(confirm: bool, what: str) -> None:
        if confirm is not True:
            raise ConfirmationRequired(f"{what} is a write; pass confirm=True")

    @staticmethod
    def _brief(issue: dict[str, Any]) -> dict[str, Any]:
        f = issue.get("fields") or {}
        return {"key": issue.get("key"), "summary": f.get("summary"),
                "status": (f.get("status") or {}).get("name"),
                "assignee": (f.get("assignee") or {}).get("displayName"),
                "type": (f.get("issuetype") or {}).get("name"),
                "priority": (f.get("priority") or {}).get("name"),
                "updated": f.get("updated")}
