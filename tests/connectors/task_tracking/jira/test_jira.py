from __future__ import annotations

import json
from pathlib import Path

import pytest

from constellation.connectors.categories.task_tracking.interface import ConfirmationRequired
from constellation.connectors.mcp_remote import McpRemote, Unavailable
from constellation.connectors.plugins.task_tracking.jira.plugin import JiraPlugin
from constellation.connectors.registry import discover

FIX = Path(__file__).parent / "fixtures"


def fx(name):
    return [{"type": "text", "text": (FIX / name).read_text()}]


class FakeClient:
    """Stands in for McpRemote: returns recorded (sanitised) replies keyed by tool."""

    def __init__(self, replies=None, error=None):
        self.calls = []
        self.error = error
        self.replies = {"getAccessibleAtlassianResources": [fx("resources.json")],
                        "searchJiraIssuesUsingJql": [fx("search_empty.json")],
                        "getJiraIssue": [fx("issue.json")],
                        "createJiraIssue": [[{"type": "text", "text": '{"data":{"key":"FAKE-9"}}'}]],
                        "editJiraIssue": [[{"type": "text", "text": '{"data":{"key":"FAKE-1"}}'}]],
                        "addOrEditJiraIssueComment": [[{"type": "text", "text": '{"data":{"commentId":"1"}}'}]]}
        self.replies.update(replies or {})

    def call(self, tool, args=None):
        self.calls.append((tool, args))
        if self.error:
            raise self.error
        q = self.replies[tool]
        return q.pop(0) if len(q) > 1 else q[0]


def make(**kw):
    c = FakeClient(**kw)
    return JiraPlugin("FAKE_JIRA_URL", client=c), c


SCOPE = {"project": "FAKE"}


def test_search_adds_project_resolves_cloud_once_and_pages():
    p, c = make(replies={"searchJiraIssuesUsingJql": [fx("search.json"), fx("search_page2.json")]})
    res = p.search(SCOPE, "statusCategory != Done ORDER BY updated DESC", limit=10)
    assert [r["key"] for r in res] == ["FAKE-2", "FAKE-1", "FAKE-0"]
    assert res[0]["status"] == "New" and res[0]["assignee"] == "Fake A" and res[1]["assignee"] is None
    searches = [a for t, a in c.calls if t == "searchJiraIssuesUsingJql"]
    assert searches[0]["jql"] == "project = FAKE AND (statusCategory != Done) ORDER BY updated DESC"
    assert searches[0]["cloudId"] == "00000000-0000-0000-0000-000000000000"
    assert searches[1]["nextPageToken"] == "FAKE-TOKEN"
    p.search(SCOPE, "project = OTHER")
    assert [t for t, _ in c.calls].count("getAccessibleAtlassianResources") == 1
    assert [a for t, a in c.calls if t == "searchJiraIssuesUsingJql"][-1]["jql"] == "project = OTHER"


def test_search_limit_truncates():
    p, _ = make(replies={"searchJiraIssuesUsingJql": [fx("search.json")]})
    assert len(p.search(SCOPE, "x", limit=1)) == 1


def test_empty_search():
    p, _ = make()
    assert p.search(SCOPE, "text ~ nothing") == []


def test_get():
    p, c = make()
    item = p.get(SCOPE, "FAKE-1")
    assert item["key"] == "FAKE-1" and item["description"] == "Fake description text" and item["priority"] == "Medium"
    assert c.calls[-1][1]["issueIdOrKey"] == "FAKE-1"


def test_writes_require_confirm_and_make_no_call():
    p, c = make()
    for call in (lambda: p.create(SCOPE, "t"), lambda: p.update(SCOPE, "FAKE-1", summary="x"),
                 lambda: p.comment(SCOPE, "FAKE-1", "hi"),
                 lambda: p.raw({"tool": "createJiraIssue", "args": {}}),
                 lambda: p.raw({"tool": "transitionJiraIssue", "args": {}})):
        with pytest.raises(ConfirmationRequired):
            call()
    assert c.calls == []


def test_confirmed_writes_map_to_tools():
    p, c = make()
    assert p.create(SCOPE, "New", "Body", confirm=True, labels=["x"]) == {"key": "FAKE-9"}
    t, a = c.calls[-1]
    assert t == "createJiraIssue" and a["projectKey"] == "FAKE" and a["issueType"] == "Task"
    assert a["description"] == "Body" and a["labels"] == ["x"]
    assert p.update(SCOPE, "FAKE-1", confirm=True, assignee={"name": "x"}) == {"key": "FAKE-1", "updated": ["assignee"]}
    assert c.calls[-1][0] == "editJiraIssue"
    assert p.comment(SCOPE, "FAKE-1", "hello", confirm=True) == {"key": "FAKE-1", "commentId": "1"}
    assert c.calls[-1][1]["commentBody"] == "hello"


def test_raw_allowlist():
    p, c = make()
    assert p.raw({"tool": "getJiraIssue", "args": {"issueIdOrKey": "FAKE-1"}})["key"] == "FAKE-1"
    with pytest.raises(PermissionError):
        p.raw({"tool": "deleteJiraIssue", "args": {}, "confirm": True})


def test_expired_login_is_clear_unavailable(tmp_path):
    cred = tmp_path / "c.json"
    cred.write_text(json.dumps({"mcpOAuth": {"plugin:atlassian:atlassian|x": {
        "accessToken": "fake", "expiresAt": 1000, "serverUrl": "https://example.invalid/mcp"}}}))
    p = JiraPlugin("FAKE_JIRA_URL", client=McpRemote("plugin:atlassian:atlassian", credentials_path=cred,
                                                     allowed_tools={"getAccessibleAtlassianResources",
                                                                    "searchJiraIssuesUsingJql"}))
    with pytest.raises(Unavailable, match="expired.*re-authenticate in Claude Code"):
        p.search(SCOPE, "x")
    v = p.verify()
    assert v["ok"] is False and "re-authenticate" in v["error"]


def test_verify_ok():
    p, _ = make()
    assert p.verify()["ok"] is True


def test_no_secret_fields_or_guessed_rest():
    src = (Path(JiraPlugin.plugin_dir()) / "plugin.py").read_text().lower()
    assert "basic " not in src and "/rest/api" not in src and "_token" not in src


def test_registry_discovers_jira_without_core_edit():
    reg = discover(use_entry_points=False)
    assert not reg.errors, reg.errors
    assert ("task_tracking", "jira") in [(p.category, p.subtype) for p in reg.plugins()]
    info = reg.plugin("task_tracking", "jira")
    assert info.skill_path and info.scripts_dir and "jql.py" in info.as_data()["scripts"]
    assert "comment" in reg.category("task_tracking").methods
