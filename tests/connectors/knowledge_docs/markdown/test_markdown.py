from __future__ import annotations

import subprocess
from datetime import datetime

import pytest

from constellation.connectors.registry import discover
from constellation.connectors.plugins.knowledge_docs.markdown.plugin import BEGIN, END, MarkdownPlugin

ENV = "FAKE_DOCS_ROOT"


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "docs/adr").mkdir(parents=True)
    (tmp_path / "docs/adr/0001-queue.md").write_text("# Use a queue\nStatus: accepted\n")
    (tmp_path / "README.md").write_text("# Demo\nOwned by team-x\n")
    (tmp_path / "CODEOWNERS").write_text("* @team-x\n")
    monkeypatch.setenv(ENV, str(tmp_path))
    return tmp_path


@pytest.fixture
def plugin(root):
    return MarkdownPlugin(ENV)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def test_verify(plugin, monkeypatch):
    assert plugin.verify() == {"ok": True, "git": False, "docs": 2}
    monkeypatch.delenv(ENV)
    assert plugin.verify()["ok"] is False


def test_list_read_search(plugin):
    docs = plugin.list_docs({})
    assert {d["ref"] for d in docs} == {"README.md", "docs/adr/0001-queue.md"}
    assert [d["title"] for d in plugin.list_docs({}, "docs/adr")] == ["Use a queue"]
    assert plugin.list_docs({"path": "docs"})[0]["ref"] == "docs/adr/0001-queue.md"
    assert "Status: accepted" in plugin.read({}, "docs/adr/0001-queue.md")
    assert plugin.search({}, "TEAM-X") == [{"ref": "README.md", "line": 2, "text": "Owned by team-x"}]


def test_path_escape_rejected(plugin):
    with pytest.raises(ValueError):
        plugin.read({}, "../etc/passwd")


def test_last_updated_mtime_and_git(plugin, root):
    assert isinstance(plugin.last_updated({}, "README.md"), datetime)
    assert plugin.last_updated({}, "missing.md") is None
    _git(root, "init", "-q")
    _git(root, "add", "README.md")
    _git(root, "commit", "-q", "-m", "x")
    ts = plugin.last_updated({}, "README.md")
    assert ts.tzinfo is not None


def test_draft_update_never_writes_and_is_idempotent(plugin, root):
    before = (root / "README.md").read_text()
    draft = plugin.draft_update({}, "README.md", {"owners": ["team-x"], "deps": "db"})
    assert (root / "README.md").read_text() == before
    assert draft.startswith(before) and BEGIN in draft and "- **owners**: team-x" in draft
    (root / "README.md").write_text(draft)
    again = plugin.draft_update({}, "README.md", {"owners": ["team-y"]})
    assert again.count(BEGIN) == 1 and "team-y" in again and "team-x\n" not in again.split(BEGIN)[1]
    assert again.split(END)[0].startswith(before)


def test_write_requires_confirm(plugin, root):
    with pytest.raises(PermissionError):
        plugin.write({}, "new.md", "x")
    assert not (root / "new.md").exists()
    plugin.write({}, "new.md", "x", confirm=True)
    assert (root / "new.md").read_text() == "x"


def test_raw(plugin, root):
    assert plugin.raw({"op": "glob", "pattern": "CODEOWNERS"}) == ["CODEOWNERS"]
    assert plugin.raw({"op": "read", "path": "CODEOWNERS"}) == "* @team-x\n"
    assert plugin.raw({"op": "grep", "pattern": r"^#\s", "glob": "**/*.md"})[0]["text"].startswith("#")
    _git(root, "init", "-q")
    assert plugin.raw({"op": "git", "args": ["status", "--short"]})["returncode"] == 0
    with pytest.raises(ValueError):
        plugin.raw({"op": "git", "args": ["commit", "-m", "x"]})
    with pytest.raises(ValueError):
        plugin.raw({"op": "nope"})


def test_discovery_finds_plugin_without_core_edit():
    reg = discover(use_entry_points=False)
    assert reg.errors == []
    info = reg.plugin("knowledge_docs", "markdown")
    assert info.cls is MarkdownPlugin and info.skill_path and info.scripts_dir
    assert "last_updated" in reg.category("knowledge_docs").methods
    assert "knowledge_docs" in [c.name for c in reg.categories()]
