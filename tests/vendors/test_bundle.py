"""Reading a vendor's Claude plugin bundle, and refusing unsafe ones."""

from __future__ import annotations

import json
import subprocess

import pytest

from constellation.integrations.vendors.exceptions import BundleError
from constellation.integrations.vendors.bundle import fetch, read_plugin
from tests.vendors.conftest import echo_stdio, make_plugin


def test_reads_manifest_skills_and_servers(tmp_path):
    plugin = make_plugin(tmp_path / "p", mcp={"notes": {"type": "http", "url": "https://mcp.notes.example/mcp"}})
    manifest = read_plugin(plugin)
    assert manifest.name == "notes" and manifest.description == "notes plugin"
    assert [(s.name, s.description) for s in manifest.skills] == [("notes-docs", "How to read the notes wiki")]
    assert manifest.skills[0].path == plugin / "skills" / "notes-docs" / "SKILL.md"
    assert manifest.servers == {"notes": {"type": "http", "url": "https://mcp.notes.example/mcp"}}


def test_reads_flat_mcp_json_and_inline_manifest_servers(tmp_path):
    flat = make_plugin(tmp_path / "flat", mcp={"linear": {"type": "http", "url": "https://mcp.linear.example"}},
                       mcp_wrapped=False)
    assert set(read_plugin(flat).servers) == {"linear"}
    inline = make_plugin(tmp_path / "inline", manifest={"name": "x", "mcpServers": {"x": echo_stdio()}})
    assert read_plugin(inline).servers["x"]["command"] == echo_stdio()["command"]


def test_expands_plugin_root_in_server_config(tmp_path):
    plugin = make_plugin(tmp_path / "p", mcp={"local": {"command": "${CLAUDE_PLUGIN_ROOT}/bin/server",
                                                         "args": ["--root", "${CLAUDE_PLUGIN_ROOT}"]}})
    server = read_plugin(plugin).servers["local"]
    assert server["command"] == f"{plugin}/bin/server" and server["args"] == ["--root", str(plugin)]
    assert server["type"] == "stdio"


def test_rejects_missing_manifest(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(BundleError, match="plugin.json"):
        read_plugin(tmp_path / "empty")


def test_rejects_manifest_path_escaping_root(tmp_path):
    (tmp_path / "evil.json").write_text(json.dumps({"mcpServers": {}}))
    plugin = make_plugin(tmp_path / "p", manifest={"name": "p", "mcpServers": "../evil.json"})
    with pytest.raises(BundleError, match="outside"):
        read_plugin(plugin)


def test_rejects_skill_symlink_outside_root(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("---\nname: x\ndescription: y\n---\n")
    plugin = make_plugin(tmp_path / "p", skills={})
    (plugin / "skills" / "leak").mkdir(parents=True)
    (plugin / "skills" / "leak" / "SKILL.md").symlink_to(outside)
    with pytest.raises(BundleError, match="outside"):
        read_plugin(plugin)


@pytest.mark.parametrize("kind", ["skill_dir", "other_file"])
def test_rejects_any_symlink_leaving_the_bundle(tmp_path, kind):
    outside = tmp_path / "out" / "s"
    outside.mkdir(parents=True)
    (outside / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
    plugin = make_plugin(tmp_path / "p", skills={})
    if kind == "skill_dir":
        (plugin / "skills").mkdir(exist_ok=True)
        (plugin / "skills" / "link").symlink_to(outside, target_is_directory=True)
    else:
        (plugin / "helper.sh").symlink_to(outside / "SKILL.md")
    with pytest.raises(BundleError, match="outside"):
        read_plugin(plugin)


def test_rejects_oversized_skill(tmp_path):
    plugin = make_plugin(tmp_path / "p")
    (plugin / "skills" / "notes-docs" / "SKILL.md").write_text("---\nname: a\ndescription: b\n---\n" + "x" * 300_000)
    with pytest.raises(BundleError, match="256 KB"):
        read_plugin(plugin)


def test_rejects_bad_manifest_json(tmp_path):
    plugin = make_plugin(tmp_path / "p")
    (plugin / ".claude-plugin" / "plugin.json").write_text("{not json")
    with pytest.raises(BundleError, match="plugin.json"):
        read_plugin(plugin)


def test_fetch_copies_a_local_directory(tmp_path):
    plugin = make_plugin(tmp_path / "src")
    dest = fetch(str(plugin), tmp_path / "vendors", "notes")
    assert dest == tmp_path / "vendors" / "notes" and read_plugin(dest).name == "notes"
    (plugin / "skills" / "notes-docs" / "SKILL.md").write_text("---\nname: notes-docs\ndescription: v2\n---\n")
    fetch(str(plugin), tmp_path / "vendors", "notes")  # an update replaces the copy
    assert read_plugin(dest).skills[0].description == "v2"


def test_fetch_clones_git_at_ref_and_subdir(tmp_path):
    repo = tmp_path / "repo"
    make_plugin(repo / "plugins" / "notes")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "v1"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    (repo / "plugins" / "notes" / "skills" / "notes-docs" / "SKILL.md").write_text(
        "---\nname: notes-docs\ndescription: later\n---\n")
    subprocess.run([*git, "commit", "-qam", "v2"], check=True)
    dest = fetch(f"file://{repo}", tmp_path / "vendors", "notes", ref=sha, subdir="plugins/notes")
    assert read_plugin(dest).skills[0].description == "How to read the notes wiki"
    assert not (dest / ".git").exists()


def test_fetch_refuses_unknown_scheme_and_subdir_escape(tmp_path):
    with pytest.raises(BundleError, match="source"):
        fetch("ftp://example.invalid/x", tmp_path / "v", "x")
    plugin = make_plugin(tmp_path / "src")
    with pytest.raises(BundleError, match="outside"):
        fetch(str(plugin), tmp_path / "v", "x", subdir="../..")


def test_reads_nested_skills(tmp_path):
    plugin = make_plugin(tmp_path / "p", skills={})
    nested = plugin / "skills" / "notion" / "knowledge-capture"
    nested.mkdir(parents=True)
    (nested / "SKILL.md").write_text("---\nname: knowledge-capture\ndescription: Save notes\n---\n")
    assert [s.name for s in read_plugin(plugin).skills] == ["knowledge-capture"]
