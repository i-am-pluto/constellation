from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone

import pytest

from constellation.graph.model.edge_type_registry import EDGE_TYPE_REGISTRY
from constellation.graph.model.models import source_rank
from constellation.graph.scanners.docs.scanner import DocsScanner
from constellation.graph.scanners.registry import discover
from constellation.graph.scanners.walker import build_repo_context


def ts(y, m, d):
    return datetime(y, m, d, tzinfo=timezone.utc).timestamp()


def write(root, rel, text, when=None):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if when:
        os.utime(p, (when, when))


@pytest.fixture(autouse=True)
def org_domain(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_ORG_EMAIL_DOMAINS", "acme.example")


@pytest.fixture
def repo(tmp_path):
    write(tmp_path, "README.md", "# Demo Repo\n\nHello\n", ts(2026, 1, 10))
    write(tmp_path, "docs/architecture.md", "---\ntitle: System Architecture\nupdated: 2026-01-01\n---\nbody\n")
    write(tmp_path, "docs/adr/0001-use-postgres.md", "# 1. Use Postgres\n")
    write(tmp_path, "docs/runbooks/restart.md",
          "# Restart\n\n## Owners\n\n- @acme/payments-team\n- alice@acme.example\n- bob@example.org\n"
          "- @carol\n", ts(2026, 3, 1))
    write(tmp_path, "docs/changelog.md", "# Changes\n")
    write(tmp_path, "services/billing/README.md", "# Billing\n\nOwner: the Finance Eng team\n", ts(2026, 1, 1))
    write(tmp_path, "services/billing/main.py", "print(1)\n", ts(2026, 6, 1))
    write(tmp_path, "main.py", "print(1)\n", ts(2026, 2, 1))
    write(tmp_path, "CODEOWNERS",
          "# comment\n* @acme/platform-team\n/services/billing/ @acme/billing-team dana@acme.example\n"
          "/docs/architecture.md @eve zed@gmail.com\n")
    return tmp_path


def run(root, changed=None):
    return DocsScanner().scan(build_repo_context(root, name="Demo"), changed)


def by_id(res):
    return {n.id: n for n in res.nodes}, {e.id: e for e in res.edges}


def test_documents_kinds_and_edges(repo):
    nodes, edges = by_id(run(repo))
    docs = {n.props["path"]: n for n in nodes.values() if n.type == "document"}
    assert {p: d.props["kind"] for p, d in docs.items()} == {
        "README.md": "readme", "docs/architecture.md": "architecture",
        "docs/adr/0001-use-postgres.md": "adr", "docs/runbooks/restart.md": "runbook",
        "services/billing/README.md": "readme"}
    assert docs["docs/architecture.md"].name == "System Architecture"
    assert docs["docs/architecture.md"].props["last_updated"] == "2026-01-01T00:00:00Z"
    d = docs["README.md"]
    assert f"documented_in:repository:demo>{d.id}" in edges
    assert "documented_in:application:billing>" + docs["services/billing/README.md"].id in edges
    for n in nodes.values():
        assert n.source == "scanner:docs" and source_rank(n.source) == 2
    for e in edges.values():
        assert e.source == "scanner:docs"


def test_stale_candidates(repo):
    nodes, _ = by_id(run(repo))
    docs = {n.props["path"]: n.props for n in nodes.values() if n.type == "document"}
    billing = docs["services/billing/README.md"]
    assert billing["stale_candidate"] and billing["covers"] == "services/billing"
    assert billing["code_last_changed"] == "2026-06-01T00:00:00Z" and billing["stale_days"] == 151
    # root readme covers whole repo; newest non-md file is billing/main.py (June) > readme (Jan)
    assert docs["README.md"]["stale_candidate"] is True
    # docs/ dir has only markdown, so nothing to be stale against
    assert docs["docs/adr/0001-use-postgres.md"]["stale_candidate"] is False
    assert docs["docs/adr/0001-use-postgres.md"]["code_last_changed"] is None


def test_codeowners_confidence_and_targets(repo):
    nodes, edges = by_id(run(repo))
    own = {e.id: e for e in edges.values() if e.type == "owned_by" and e.props["via"] == "codeowners"}
    assert all(e.confidence == 0.9 for e in own.values())
    assert "owned_by:repository:demo>party:team:platform" in own
    assert "owned_by:application:billing>party:team:billing" in own
    assert "owned_by:application:billing>party:person:dana" in own
    arch = "document:demo/docs/architecture.md"
    assert f"owned_by:{arch}>party:person:eve" in own
    assert not any("gmail" in k or "zed" in k for k in nodes)
    assert nodes["party:person:dana"].name == "Dana" and nodes["party:person:dana"].props["kind"] == "person"
    assert nodes["party:team:platform"].props["kind"] == "team"


def test_prose_owners_at_half_confidence(repo):
    nodes, edges = by_id(run(repo))
    prose = {e.id: e for e in edges.values() if e.props.get("via") == "prose"}
    assert all(e.confidence == 0.5 for e in prose.values())
    assert "owned_by:repository:demo>party:team:payments" in prose
    assert "owned_by:repository:demo>party:person:alice" in prose
    assert "owned_by:repository:demo>party:person:carol" in prose
    assert "owned_by:application:billing>party:team:finance-eng" in prose
    assert not any("bob" in k or "example" in k for k in nodes)


def test_no_emails_stored(repo):
    res = run(repo)
    blob = " ".join(n.model_dump_json() for n in res.nodes) + " ".join(e.model_dump_json() for e in res.edges)
    assert "@" not in blob.replace("@acme", "")  # no email addresses
    assert "acme.example" not in blob and "gmail" not in blob


def test_edges_obey_registry_and_idempotent(repo):
    a, b = run(repo), run(repo)
    assert sorted(n.id for n in a.nodes) == sorted(n.id for n in b.nodes)
    assert sorted(e.id for e in a.edges) == sorted(e.id for e in b.edges)
    types = {n.id: n.type for n in a.nodes}
    for e in a.edges:
        src = types.get(e.src) or e.src.split(":")[0]
        dst = types.get(e.dst) or e.dst.split(":")[0]
        assert EDGE_TYPE_REGISTRY[e.type].allows(src, dst), e.id


def test_incremental_only_changed_and_covered(repo):
    res = run(repo, ["docs/adr/0001-use-postgres.md"])
    assert [n.props["path"] for n in res.nodes if n.type == "document"] == ["docs/adr/0001-use-postgres.md"]
    res = run(repo, ["services/billing/main.py"])
    assert {n.props["path"] for n in res.nodes if n.type == "document"} == {"services/billing/README.md", "README.md"}
    assert not any(e.props.get("via") == "codeowners" for e in run(repo, ["main.py"]).edges)
    res = run(repo, ["CODEOWNERS"])
    assert any(e.props.get("via") == "codeowners" for e in res.edges)


def test_supports_and_discovery(tmp_path):
    ctx = build_repo_context(tmp_path, name="Empty")
    write(tmp_path, "a.py", "x\n")
    assert not DocsScanner().supports(ctx)
    write(tmp_path, "README.md", "# hi\n")
    assert DocsScanner().supports(ctx)
    assert "docs" in [s.name for s in discover().list()]


@pytest.mark.skipif(shutil.which("git") is None, reason="git missing")
def test_git_dates(tmp_path):
    def git(*a, date):
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date,
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, env=env)
    git("init", "-q", date="2026-01-01T00:00:00Z")
    write(tmp_path, "README.md", "# R\n")
    write(tmp_path, "app.py", "x\n")
    git("add", ".", date="2026-01-01T00:00:00Z")
    git("commit", "-qm", "one", date="2026-01-05T12:00:00Z")
    write(tmp_path, "app.py", "y\n")
    git("commit", "-qam", "two", date="2026-02-10T12:00:00Z")
    nodes, _ = by_id(run(tmp_path))
    p = nodes["document:demo/README.md"].props
    assert p["last_updated"] == "2026-01-05T12:00:00Z"
    assert p["code_last_changed"] == "2026-02-10T12:00:00Z" and p["stale_days"] == 36


def test_without_org_domains_every_email_owner_counts(repo, monkeypatch):
    """With no org domains configured, an owner listed by email is a person whatever the domain."""
    monkeypatch.delenv("CONSTELLATION_ORG_EMAIL_DOMAINS")
    nodes = {n.id for n in run(repo).nodes}
    assert "party:person:bob" in nodes
