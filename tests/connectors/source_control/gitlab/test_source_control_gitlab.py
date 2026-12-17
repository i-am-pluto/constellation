import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from constellation.connectors.plugins.source_control.gitlab import plugin as mod
from constellation.connectors.plugins.source_control.gitlab.plugin import GitLabError, GitLabPlugin
from constellation.connectors.registry import discover

FX = Path(__file__).parent / "fixtures"
SCOPE = {"project": "demo/app"}


def fx(name):
    return (FX / name).read_text()


@pytest.fixture
def glab(monkeypatch):
    """Mock subprocess.run: routes on the endpoint substring, records calls."""
    calls = []
    routes = {
        "/repository/commits": "commits.json", "/merge_requests": "mrs.json", "/pipelines": "pipelines.json",
        "/deployments": "deployments.json", "/search": "search.json", "api user": "user.json",
        "/repository/files/": None, "projects/demo%2Fapp?": None,
    }

    def run(cmd, **kw):
        calls.append((cmd, kw))
        line = " ".join(cmd)
        if "/repository/files/" in line:
            return subprocess.CompletedProcess(cmd, 0, "line1\nline2\n", "")
        for key, name in routes.items():
            if name and key in line:
                return subprocess.CompletedProcess(cmd, 0, fx(name), "")
        if cmd[-1] == "projects/demo%2Fapp":
            return subprocess.CompletedProcess(cmd, 0, fx("project.json"), "")
        return subprocess.CompletedProcess(cmd, 1, "", "404 Not Found")

    monkeypatch.setattr(mod.subprocess, "run", run)
    monkeypatch.setenv("FAKE_GL_TOKEN", "fake-token-value")
    calls_list = calls
    return calls_list


@pytest.fixture
def p():
    return GitLabPlugin("FAKE_GL_TOKEN")


def test_verify_ok_and_auth_env(glab, p):
    assert p.verify() == {"ok": True, "user": "demo-bot"}
    assert glab[0][1]["env"]["GITLAB_TOKEN"] == "fake-token-value"


def test_verify_failure(monkeypatch, p):
    monkeypatch.setattr(mod.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 1, "", "401 Unauthorized"))
    r = p.verify()
    assert r["ok"] is False and "401" in r["error"]


def test_get_repo_and_alias(glab, p):
    assert p.get_repo(SCOPE)["default_branch"] == "main"
    assert p.repo_info(SCOPE)["id"] == 1
    assert glab[0][0] == ["glab", "api", "projects/demo%2Fapp"]


def test_list_changes_since(glab, p):
    out = p.list_changes(SCOPE, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert {c["kind"] for c in out} == {"commit", "merge_request"}
    assert "since=2026-12-01T00%3A00%3A00Z" in " ".join(glab[0][0])


def test_read_file(glab, p):
    assert p.read_file(SCOPE, "src/a.py", "main") == "line1\nline2\n"
    assert "src%2Fa.py/raw?ref=main" in glab[0][0][-1]
    p.read_file(SCOPE, "README.md")
    assert "ref=HEAD" in glab[1][0][-1]


def test_search(glab, p):
    assert p.search(SCOPE, "demo")[0]["filename"] == "a.py"
    assert "scope=blobs" in glab[0][0][-1] and "search=demo" in glab[0][0][-1]


def test_merge_requests_pipelines_deployments(glab, p):
    assert p.merge_requests(SCOPE)[0]["iid"] == 7
    assert "state=opened" in glab[0][0][-1]
    assert p.pipelines(SCOPE, ref="main", status="failed")[0]["id"] == 55
    assert "ref=main" in glab[1][0][-1] and "status=failed" in glab[1][0][-1]
    assert p.deployments(SCOPE, environment="prod")[0]["status"] == "success"
    assert "environment=prod" in glab[2][0][-1]


def test_raw_list_dict_and_text(glab, p, monkeypatch):
    assert p.raw(["projects/demo%2Fapp/pipelines"])[0]["id"] == 55
    assert p.raw({"args": ["projects/demo%2Fapp/deployments"], "scope": {"host": "gl.example.test"}})[0]["id"] == 9
    assert glab[1][1]["env"]["GITLAB_HOST"] == "gl.example.test"
    monkeypatch.setattr(mod.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 0, "plain text", ""))
    assert p.raw(["x"]) == "plain text"
    with pytest.raises(GitLabError):
        p.raw([])


def test_missing_project_and_missing_glab(monkeypatch, p):
    with pytest.raises(GitLabError):
        p.get_repo({})

    def boom(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(mod.subprocess, "run", boom)
    with pytest.raises(GitLabError, match="not found"):
        p.get_repo(SCOPE)


def test_config_schema_and_files():
    assert "endpoint_ref" in GitLabPlugin.config_schema["required"]
    assert GitLabPlugin.skill_path().is_file()
    assert (GitLabPlugin.scripts_dir() / "failed_pipelines.sh").is_file()


def test_discovery_lists_plugin_without_core_edit():
    reg = discover(use_entry_points=False)
    info = reg.plugin("source_control", "gitlab")
    assert info.cls is GitLabPlugin and info.skill_path is not None
    assert "gitlab" in reg.category("source_control").plugins
    assert not [e for e in reg.errors if "source_control" in e]
