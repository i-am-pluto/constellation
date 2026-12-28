from pathlib import Path

import pytest

from constellation.integrations.connectors.catalog import catalog_entry
from constellation.integrations.vendors.local_server import docker_logs
from constellation.integrations.vendors.local_server.server import FAMILIES


def fake(monkeypatch, output="", code=0):
    calls = []

    def run_command(argv):
        calls.append(argv)
        return code, output

    monkeypatch.setattr(docker_logs, "run_command", run_command)
    return calls


def test_family_and_bundle_are_read_only_logs():
    assert {name for name, _, a in FAMILIES["docker-logs"] if a.read_only_hint} == {"docker_check", "list_containers",
                                                                                    "container_logs"}
    entry = catalog_entry("docker-logs")
    assert entry["categories"] == ["logs"] and Path(entry["source"]).is_dir()


def test_logs_filter_by_text_and_report_counts(monkeypatch):
    calls = fake(monkeypatch, "t1 ok\nt2 ERROR boom\nt3 ok\n")
    out = docker_logs.container_logs("notes", since="1h", contains="error")
    assert out["lines"] == ["t2 ERROR boom"] and out["read"] == 3 and out["truncated"] is False
    assert calls[0][:3] == ["docker", "logs", "--timestamps"] and calls[0][-1] == "notes"


def test_cut_output_says_so_and_keeps_the_newest(monkeypatch):
    fake(monkeypatch, "".join(f"line {i}\n" for i in range(50)))
    out = docker_logs.container_logs("notes", tail=10)
    assert out["truncated"] is True and out["lines"][-1] == "line 49" and len(out["lines"]) == 10


@pytest.mark.parametrize("args", [{"container": "--help"}, {"container": "a b"}, {"container": "x", "since": "-f"}])
def test_arguments_cannot_become_flags(monkeypatch, args):
    calls = fake(monkeypatch)
    with pytest.raises(ValueError):
        docker_logs.container_logs(**args)
    assert calls == []


def test_an_unreadable_container_is_an_error_not_empty_logs(monkeypatch):
    fake(monkeypatch, "Error: No such container: ghost", code=1)
    with pytest.raises(RuntimeError, match="No such container"):
        docker_logs.container_logs("ghost")


def test_secrets_are_redacted_and_timestamps_kept(monkeypatch):
    fake(monkeypatch, "2026-12-25T10:11:12.123456789Z login password=hunter2\n")
    wrapped = dict((n, fn) for n, fn, _ in FAMILIES["docker-logs"])["container_logs"]
    from constellation.integrations.vendors.local_server.server import _scrubbed

    line = _scrubbed(wrapped)("notes")["lines"][0]
    assert "hunter2" not in line and line.startswith("2026-12-25T10:11:12")
