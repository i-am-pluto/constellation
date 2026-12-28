"""kubectl tools: read-only cluster access with the context from KUBE_CONTEXT."""

from __future__ import annotations

from pathlib import Path

import pytest

from constellation.integrations.vendors.local_server import kubectl
from constellation.integrations.vendors.local_server.exceptions import KubectlError, ReadOnlyViolation

FIX = Path(__file__).parent / "kubectl_fixtures"


class FakeCli:
    def __init__(self, rc=0, err=""):
        self.calls, self.rc, self.err = [], rc, err

    def __call__(self, argv, env):
        self.calls.append((argv, env))
        if self.rc:
            return self.rc, "", self.err
        for word, name in (("describe", "describe.txt"), ("logs", "logs.txt"), ("events", "events.json")):
            if word in argv:
                return 0, (FIX / name).read_text(), ""
        if "namespaces" in argv:
            return 0, "namespace/demo\n", ""
        return 0, (FIX / "pods.json").read_text(), ""


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCli()
    monkeypatch.setenv("KUBE_CONTEXT", "demo-context")
    monkeypatch.setattr(kubectl, "run_command", fake)
    return fake


def test_check_uses_context(cli):
    assert kubectl.check()["ok"] is True
    assert cli.calls[0][0][:3] == ["kubectl", "--context", "demo-context"]


def test_check_failure_reported(monkeypatch):
    monkeypatch.setattr(kubectl, "run_command", FakeCli(rc=1, err="Unable to connect"))
    result = kubectl.check()
    assert result["ok"] is False and "Unable" in result["detail"]


def test_get_pods(cli):
    pods = kubectl.get("pods", namespace="demo")
    assert [p["metadata"]["name"] for p in pods] == ["demo-api-1", "demo-api-2"]
    assert cli.calls[0][0][-4:] == ["-n", "demo", "-o", "json"]


def test_events_sorted_and_limited(cli):
    assert [e["reason"] for e in kubectl.events(namespace="demo", limit=2)] == ["Pulled", "BackOff"]


def test_logs_scrubbed(cli):
    out = kubectl.logs("demo-api-1", namespace="demo", tail=50)
    assert "ERROR boom" in out and "hunter2" not in out
    assert "--tail=50" in cli.calls[0][0]


def test_describe(cli):
    assert "demo-api-1" in kubectl.describe("pod", "demo-api-1", namespace="demo")


def test_run_read_only_ok(cli):
    assert "demo-api-1" in kubectl.run(["get", "pods", "-n", "demo", "-o", "wide"])


@pytest.mark.parametrize("args", [
    ["delete", "pod", "x"], ["apply", "-f", "x.yaml"], ["exec", "p", "--", "sh"],
    ["scale", "deploy/x", "--replicas=0"], ["patch", "deploy", "x"], [], ["--context", "other", "get", "pods"],
    ["get", "pods", "--token=abc"], ["get", "secrets", "-n", "demo"], ["describe", "secret/x"],
    ["get", "pods", "--server=http://elsewhere"], ["get", "pods", "-s", "http://elsewhere"],
    ["get", "pods", "--insecure-skip-tls-verify"], ["get", "pods", "--certificate-authority=/x"],
    ["get", "--raw", "/api/v1/namespaces/x/secrets"], ["get", "secret.v1", "x"], ["get", "Secrets.v1/x"],
    ["describe", "secret.v1.", "x"],
])
def test_run_rejects_mutating_and_unsafe(cli, args):
    with pytest.raises(ReadOnlyViolation):
        kubectl.run(args)
    assert cli.calls == []


def test_command_error_raised(monkeypatch):
    monkeypatch.setattr(kubectl, "run_command", FakeCli(rc=1, err="forbidden"))
    with pytest.raises(KubectlError):
        kubectl.get("pods", namespace="demo")
