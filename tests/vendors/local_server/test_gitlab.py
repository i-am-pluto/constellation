"""gitlab tools: the glab CLI with GITLAB_TOKEN / GITLAB_HOST from the vendor login."""

from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from constellation.integrations.vendors.local_server import gitlab
from constellation.integrations.vendors.local_server.exceptions import GitLabError

FX = Path(__file__).parent / "gitlab_fixtures"
PROJECT = "demo/app"


@pytest.fixture
def glab(monkeypatch):
    """Fake subprocess.run for glab: answers by endpoint, records calls."""
    calls = []
    routes = {"/repository/commits": "commits.json", "/merge_requests": "mrs.json", "/pipelines": "pipelines.json",
              "/deployments": "deployments.json", "/search": "search.json", "api user": "user.json"}

    def run(cmd, **kw):
        calls.append((cmd, kw))
        line = " ".join(cmd)
        if "/repository/files/" in line:
            return subprocess.CompletedProcess(cmd, 0, "line1\nline2\n", "")
        for key, name in routes.items():
            if key in line:
                return subprocess.CompletedProcess(cmd, 0, (FX / name).read_text(), "")
        if cmd[-1] == "projects/demo%2Fapp":
            return subprocess.CompletedProcess(cmd, 0, (FX / "project.json").read_text(), "")
        return subprocess.CompletedProcess(cmd, 1, "", "404 Not Found")

    monkeypatch.setattr(gitlab.subprocess, "run", run)
    monkeypatch.setenv("GITLAB_TOKEN", "fake-token-value")
    return calls


def test_check_ok(glab):
    assert gitlab.check() == {"ok": True, "user": "demo-bot"}
    assert glab[0][1]["env"]["GITLAB_TOKEN"] == "fake-token-value"


def test_check_failure(monkeypatch):
    monkeypatch.setattr(gitlab.subprocess, "run",
                        lambda c, **k: subprocess.CompletedProcess(c, 1, "", "401 Unauthorized"))
    result = gitlab.check()
    assert result["ok"] is False and "401" in result["error"]


def test_repo(glab):
    assert gitlab.repo(PROJECT)["default_branch"] == "main"
    assert glab[0][0] == ["glab", "api", "projects/demo%2Fapp"]


def test_changes_since(glab):
    out = gitlab.changes(PROJECT, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert {c["kind"] for c in out} == {"commit", "merge_request"}
    assert "since=2026-12-01T00%3A00%3A00Z" in " ".join(glab[0][0])


def test_read_file(glab):
    assert gitlab.read_file(PROJECT, "src/a.py", "main") == "line1\nline2\n"
    assert "src%2Fa.py/raw?ref=main" in glab[0][0][-1]
    gitlab.read_file(PROJECT, "README.md")
    assert "ref=HEAD" in glab[1][0][-1]


def test_search(glab):
    assert gitlab.search(PROJECT, "demo")[0]["filename"] == "a.py"
    assert "scope=blobs" in glab[0][0][-1] and "search=demo" in glab[0][0][-1]


def test_merge_requests_pipelines_deployments(glab):
    assert gitlab.merge_requests(PROJECT)[0]["iid"] == 7
    assert "state=opened" in glab[0][0][-1]
    assert gitlab.pipelines(PROJECT, ref="main", status="failed")[0]["id"] == 55
    assert "ref=main" in glab[1][0][-1] and "status=failed" in glab[1][0][-1]
    assert gitlab.deployments(PROJECT, environment="prod")[0]["status"] == "success"
    assert "environment=prod" in glab[2][0][-1]


def test_api_get(glab, monkeypatch):
    assert gitlab.api("projects/demo%2Fapp/pipelines")[0]["id"] == 55
    monkeypatch.setattr(gitlab.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 0, "plain text", ""))
    assert gitlab.api("x") == "plain text"


@pytest.mark.parametrize("endpoint", ["", "projects/1 -X POST", "-X", "--method=DELETE"])
def test_api_is_get_only(glab, endpoint):
    with pytest.raises(GitLabError):
        gitlab.api(endpoint)
    assert glab == []


def test_missing_project_and_missing_glab(monkeypatch):
    with pytest.raises(GitLabError):
        gitlab.repo("")

    def missing(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(gitlab.subprocess, "run", missing)
    with pytest.raises(GitLabError, match="not found"):
        gitlab.repo(PROJECT)


def test_agent_cannot_choose_the_host():
    """GITLAB_TOKEN would go to whatever host the agent named; the host comes from the vendor settings only."""
    import inspect
    for name in ("repo", "merge_requests", "changes", "read_file", "search", "pipelines", "deployments", "api"):
        assert "host" not in inspect.signature(getattr(gitlab, name)).parameters, name
