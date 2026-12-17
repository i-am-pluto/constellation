from __future__ import annotations

from pathlib import Path

import pytest

from constellation.connectors.base import SubtypePlugin
from constellation.connectors.categories.kubernetes_observability.interface import KubernetesObservability
from constellation.connectors.plugins.kubernetes_observability.kubectl.plugin import (
    KubectlError, KubectlPlugin, ReadOnlyViolation)
from constellation.connectors.registry import discover

FIX = Path(__file__).parent / "fixtures"
SCOPE = {"namespace": "demo"}


class Fake:
    def __init__(self, rc=0, err=""):
        self.calls, self.rc, self.err = [], rc, err

    def __call__(self, argv, env):
        self.calls.append((argv, env))
        verb = argv[argv.index("kubectl") + 1:]
        verb = [a for a in verb if a not in ("--context",)]
        if self.rc:
            return self.rc, "", self.err
        if "describe" in argv:
            return 0, (FIX / "describe.txt").read_text(), ""
        if "logs" in argv:
            return 0, (FIX / "logs.txt").read_text(), ""
        if "events" in argv:
            return 0, (FIX / "events.json").read_text(), ""
        if "namespaces" in argv:
            return 0, "namespace/demo\n", ""
        return 0, (FIX / "pods.json").read_text(), ""


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("KCTX", "demo-context")
    monkeypatch.setenv("KCTX_PROFILE", "readonly")
    return Fake()


@pytest.fixture
def plugin(fake):
    return KubectlPlugin("KCTX", runner=fake)


def test_is_plugin_and_interface(plugin):
    assert isinstance(plugin, SubtypePlugin) and isinstance(plugin, KubernetesObservability)
    assert plugin.config_schema["required"] == ["endpoint_ref"]


def test_verify_ok_and_context_profile(plugin, fake):
    assert plugin.verify()["ok"] is True
    argv, env = fake.calls[0]
    assert argv[:3] == ["kubectl", "--context", "demo-context"]
    assert env["AWS_PROFILE"] == "readonly"


def test_verify_failure_reported():
    p = KubectlPlugin("KCTX", runner=Fake(rc=1, err="Unable to connect"))
    r = p.verify()
    assert r["ok"] is False and "Unable" in r["detail"]


def test_pods_and_get(plugin, fake):
    pods = plugin.pods(SCOPE)
    assert [p["metadata"]["name"] for p in pods] == ["demo-api-1", "demo-api-2"]
    assert fake.calls[0][0][-4:] == ["-n", "demo", "-o", "json"]


def test_events_sorted_and_limited(plugin):
    ev = plugin.events(SCOPE, limit=2)
    assert [e["reason"] for e in ev] == ["Pulled", "BackOff"]


def test_logs_scrubbed(plugin, fake):
    out = plugin.logs(SCOPE, "demo-api-1", tail=50)
    assert "ERROR boom" in out and "hunter2" not in out
    assert "--tail=50" in fake.calls[0][0]


def test_describe(plugin):
    assert "demo-api-1" in plugin.describe(SCOPE, "pod", "demo-api-1")


def test_raw_read_only_ok(plugin):
    assert "demo-api-1" in plugin.raw(["get", "pods", "-n", "demo", "-o", "wide"])


@pytest.mark.parametrize("args", [
    ["delete", "pod", "x"], ["apply", "-f", "x.yaml"], ["exec", "p", "--", "sh"],
    ["scale", "deploy/x", "--replicas=0"], ["patch", "deploy", "x"], [], ["--context", "other", "get", "pods"],
    ["get", "pods", "--token=abc"], ["get", "secrets", "-n", "demo"], ["describe", "secret/x"],
])
def test_raw_rejects_mutating_and_unsafe(plugin, fake, args):
    with pytest.raises(ReadOnlyViolation):
        plugin.raw(args)
    assert fake.calls == []


def test_command_error_raised():
    with pytest.raises(KubectlError):
        KubectlPlugin("KCTX", runner=Fake(rc=1, err="forbidden")).pods(SCOPE)


def test_discovery_lists_plugin_without_core_edit():
    reg = discover(use_entry_points=False)
    keys = [(p.category, p.subtype) for p in reg.plugins()]
    assert ("kubernetes_observability", "kubectl") in keys
    info = reg.plugin("kubernetes_observability", "kubectl")
    assert info.skill_path is not None and info.cls is KubectlPlugin
    assert reg.category("kubernetes_observability").skill_path is not None
    assert not [e for e in reg.errors if "kubectl" in e]
