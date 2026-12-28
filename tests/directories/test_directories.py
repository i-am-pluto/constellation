"""Context directories: a repository that describes many apps, added once and read by any run."""

from __future__ import annotations

import asyncio

import pytest

from constellation.integrations.directories import service as directories
from constellation.graph.model.models import Node
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.models import RunContext
from constellation.integrations.vendors.local_server import context_repo
from constellation.workflows.tools.assembly import run_assembly
from tests.chat.test_runner import events, new_chat, turn
from tests.links.test_app_links import NOTES, PULSE, USER, call, seed


@pytest.fixture
def veritas(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(tmp_path))
    monkeypatch.setenv("CONSTELLATION_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CONSTELLATION_ORG_EMAIL_DOMAINS", "corp.test")
    repo = tmp_path / "veritas"
    (repo / "apps").mkdir(parents=True)
    (repo / "DIRECTORY.md").write_text("Each app is apps/<name>.yaml with owner and clusters.\n")
    (repo / "apps" / "notes.yaml").write_text("owner: team-ink@corp.test\nclusters: [blue]\n")
    (repo / "secrets.yml").write_text("cluster token hunter2")
    (repo / "logo.png").write_bytes(b"\x89PNG\x00\x01blue")
    return repo


def test_the_connector_reads_the_repo_and_never_secrets(veritas, monkeypatch):
    monkeypatch.setenv("CONTEXT_ROOT", str(veritas))
    assert context_repo.check()["ok"] and "apps/<name>.yaml" in context_repo.guide()["guide"]
    assert context_repo.list_files()["files"] == ["DIRECTORY.md", "apps/notes.yaml"]
    assert "team-ink" in context_repo.read("apps/notes.yaml")["text"]
    assert [(h["path"], h["line"]) for h in context_repo.search("blue")["hits"]] == [("apps/notes.yaml", 2)]
    for path in ("secrets.yml", "../x", "/etc/passwd", "logo.png"):
        with pytest.raises(ValueError):
            context_repo.read(path)


def assembled(env, app_id=None):
    return asyncio.run(run_assembly(env["graph"], env["services"].vendors,
                                    RunContext(run_id="r", chat_id="c", application_id=app_id)))


def test_an_added_directory_is_read_by_every_run_without_links(chat_env, veritas):
    seed(chat_env)
    chat = new_chat(chat_env)
    turn(chat_env, chat.id, "add veritas", [("tool", "propose_directory",
                                            {"name": "Veritas", "location": str(veritas), "reason": "you asked"})])
    [(_, card)] = events(chat_env, chat.id, "proposal")
    assert card["kind"] == "directory" and chat_env["services"].vendors.list() == []
    done = asyncio.run(chat_env["runner"].decide(chat.id, card["id"], "accept", None, by="local"))
    assert done.status == "applied" and done.outcome["status"] == "ready", done.outcome
    for app_id in (NOTES, PULSE, None):
        assembly = assembled(chat_env, app_id)
        assert ("veritas-context-repo", "context_read") in assembly.allowed_tools
        assert "Directories" in assembly.prompt_skill_index and "Veritas" in assembly.prompt_skill_index
        assert "# Directories" in assembly.prompt_skill_index


def test_a_directory_can_be_for_some_apps_only_and_keeps_what_it_learned(chat_env, veritas):
    graph = seed(chat_env)
    vendors = chat_env["services"].vendors
    asyncio.run(directories.add(graph, vendors, "Veritas", str(veritas), app_ids=[NOTES], by="local"))
    assert any("context_read" in t for t in assembled(chat_env, NOTES).allowed_tools)
    assert not any("context_read" in t for t in assembled(chat_env, PULSE).allowed_tools)
    assert graph.get_edge(f"listed_in:{NOTES}>connector:directory-veritas").locked
    # saying it again changes who uses it and how to read it; it is not added twice
    asyncio.run(directories.add(graph, vendors, "Veritas", str(veritas), guide="Owners are in apps/.", app_ids=[], by="local"))
    assert len(vendors.list()) == 1 and "Owners are in apps/." in assembled(chat_env, PULSE).prompt_skill_index


def test_only_repository_folders_and_clone_urls_can_be_directories(chat_env, veritas, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_REPOS_ROOT", str(veritas))
    seed(chat_env)
    for location in ("/etc", str(tmp_path), "file:///etc", "--upload-pack=x", "http://x.test/r.git"):
        with pytest.raises(ToolFailure):
            call(chat_env, "propose_directory", name="x", location=location, reason="r")
    with pytest.raises(ToolFailure, match="propose_directory"):
        call(chat_env, "propose_connection", catalog_id="context-repo", reason="r")
    assert chat_env["services"].vendors.list() == []


def test_the_connections_page_can_add_one(chat_env, veritas, monkeypatch):
    from fastapi.testclient import TestClient

    from constellation.api.app import create_app

    monkeypatch.setenv("DATABASE_URL", chat_env["db_url"])
    client = TestClient(create_app())
    assert 'id="directory-form"' in client.get("/vendors").text
    made = client.post("/api/directories", json={"name": "Veritas", "location": str(veritas)})
    assert made.status_code == 201 and made.json()["vendor_id"] == "veritas"
    assert client.post("/api/directories", json={"name": "bad", "location": "/etc"}).status_code == 422
