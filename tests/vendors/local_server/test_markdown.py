"""markdown tools: docs in a local directory or git checkout (DOCS_ROOT)."""

from __future__ import annotations

import subprocess
from datetime import datetime

import pytest

from constellation.integrations.vendors.local_server import markdown
from constellation.integrations.vendors.local_server.markdown import BEGIN, END


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "docs/adr").mkdir(parents=True)
    (tmp_path / "docs/adr/0001-queue.md").write_text("# Use a queue\nStatus: accepted\n")
    (tmp_path / "README.md").write_text("# Demo\nOwned by team-x\n")
    (tmp_path / "CODEOWNERS").write_text("* @team-x\n")
    monkeypatch.setenv("DOCS_ROOT", str(tmp_path))
    return tmp_path


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def test_check(root, monkeypatch):
    assert markdown.check() == {"ok": True, "git": False, "docs": 2}
    monkeypatch.delenv("DOCS_ROOT")
    assert markdown.check()["ok"] is False


def test_list_read_search(root):
    assert {d["ref"] for d in markdown.list_docs()} == {"README.md", "docs/adr/0001-queue.md"}
    assert [d["title"] for d in markdown.list_docs(prefix="docs/adr")] == ["Use a queue"]
    assert markdown.list_docs(path="docs")[0]["ref"] == "docs/adr/0001-queue.md"
    assert "Status: accepted" in markdown.read("docs/adr/0001-queue.md")
    assert markdown.search("TEAM-X") == [{"ref": "README.md", "line": 2, "text": "Owned by team-x"}]


def test_path_escape_rejected(root):
    with pytest.raises(ValueError):
        markdown.read("../etc/passwd")


def test_last_updated_mtime_and_git(root):
    assert isinstance(markdown.last_updated("README.md"), datetime)
    assert markdown.last_updated("missing.md") is None
    git(root, "init", "-q")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", "x")
    assert markdown.last_updated("README.md").tzinfo is not None


def test_draft_update_never_writes_and_is_idempotent(root):
    before = (root / "README.md").read_text()
    draft = markdown.draft_update("README.md", {"owners": ["team-x"], "deps": "db"})
    assert (root / "README.md").read_text() == before
    assert draft.startswith(before) and BEGIN in draft and "- **owners**: team-x" in draft
    (root / "README.md").write_text(draft)
    again = markdown.draft_update("README.md", {"owners": ["team-y"]})
    assert again.count(BEGIN) == 1 and "team-y" in again and "team-x\n" not in again.split(BEGIN)[1]
    assert again.split(END)[0].startswith(before)


def test_write(root):
    markdown.write("new.md", "x")
    assert (root / "new.md").read_text() == "x"


def test_grep_and_history(root):
    assert markdown.grep(r"^#\s", "**/*.md")[0]["text"].startswith("#")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "add readme")
    entries = markdown.history("README.md")
    assert len(entries) == 1 and entries[0].endswith("add readme")
    with pytest.raises(ValueError):
        markdown.history("../elsewhere.md")


def test_no_free_form_git_tool():
    """Free-form git arguments can run commands (--open-files-in-pager) and write files (--output)."""
    from constellation.integrations.vendors.local_server.server import FAMILIES
    assert not hasattr(markdown, "git")
    assert "markdown_git" not in {name for name, _, _ in FAMILIES["markdown"]}


def test_globs_and_symlinks_cannot_leave_the_root(root, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.md").write_text("# Secret\nDoc token\n")
    relative = f"../{outside.name}/*"
    root_link = root / "linked.md"
    root_link.symlink_to(outside / "secret.md")
    (root.parent / outside.name).exists() or pytest.skip("tmp dirs not siblings")
    assert markdown.grep("Doc", relative) == [] and markdown.grep("Secret", "**/*") == []
    assert markdown.list_docs(globs=[relative]) == []
    assert "linked.md" not in {d["ref"] for d in markdown.list_docs()}
    assert markdown.search("token") == []
