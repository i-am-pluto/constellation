from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from constellation.graph.model.edge_type_registry import EDGE_TYPE_REGISTRY
from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.scanners.manifests.scanner import ManifestScanner, category_hint, external_host
from constellation.graph.scanners.registry import discover
from constellation.graph.scanners.walker import build_repo_context


def w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text))


DEPLOY = """\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-api
  namespace: pay
  labels: {app.kubernetes.io/name: payments-api}
spec:
  replicas: 2
  template:
    metadata:
      labels: {app.kubernetes.io/name: payments-api}
    spec:
      containers:
        - name: api
          image: registry.example.test/payments-api:1.2.3
          env:
            - {name: LOG_ENDPOINT_URL, value: "https://user:fakepass@logs.example.test/v1?token=abc"}
            - {name: DB_HOST, value: "db.pay.svc.cluster.local"}
            - {name: PLAIN, value: "hello"}
---
apiVersion: v1
kind: Service
metadata: {name: payments-svc}
spec:
  selector: {app.kubernetes.io/name: payments-api}
  ports: [{port: 80}]
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: payments}
spec:
  rules:
    - host: pay.example.test
      http: {paths: [{path: /, backend: {service: {name: payments-svc}}}]}
---
apiVersion: batch/v1
kind: CronJob
metadata: {name: nightly, labels: {app: nightly-job}}
spec:
  jobTemplate:
    spec:
      template:
        spec:
          containers: [{name: c, image: "img:1"}]
"""


@pytest.fixture
def plain(tmp_path):
    w(tmp_path, "k8s/prod/deploy.yaml", DEPLOY)
    return tmp_path


def run(root, changed=None, **kw):
    s = ManifestScanner(**kw)
    return s.scan(build_repo_context(root, name="Demo"), changed)


def by_id(items):
    return {i.id: i for i in items}


def test_plain_k8s(plain):
    r = run(plain)
    n, e = by_id(r.nodes), by_id(r.edges)
    assert "application:payments-api" in n and "application:nightly-job" in n
    dep = n["deployment:payments-api@prod"]
    assert dep.type == NodeType.DEPLOYMENT and dep.confidence == 0.95
    assert dep.source == "scanner:k8s-manifests"
    assert dep.props["namespace"] == "pay" and dep.props["replicas"] == 2
    assert dep.props["ingress_hosts"] == ["pay.example.test"]
    assert dep.props["services"] == [{"name": "payments-svc", "ports": [80]}]
    de = e["deployed_as:application:payments-api>deployment:payments-api@prod"]
    assert de.props["namespace"] == "pay" and de.props["labels"]["app.kubernetes.io/name"] == "payments-api"
    assert "deployment:nightly-job@prod" in n
    assert "contains:repository:demo>application:payments-api" in e


def test_connector_scope_on_edge_and_no_secrets(plain):
    r = run(plain)
    n, e = by_id(r.nodes), by_id(r.edges)
    c = n["connector:logs.example.test"]
    assert c.type == NodeType.CONNECTOR and c.confidence < 0.9
    assert c.props == {"endpoint_ref": "LOG_ENDPOINT_URL", "category_hint": "logs"}
    assert "connector:db.pay.svc.cluster.local" not in n
    edge = e["logs_in:application:payments-api>connector:logs.example.test"]
    assert edge.props["env_var"] == "LOG_ENDPOINT_URL" and edge.props["namespace"] == "pay"
    blob = repr(r.model_dump())
    assert "fakepass" not in blob and "token=abc" not in blob


def test_edges_obey_registry(plain):
    for ed in run(plain).edges:
        s, d = ed.src.split(":", 1)[0], ed.dst.split(":", 1)[0]
        assert EDGE_TYPE_REGISTRY[ed.type].allows(NodeType(s), NodeType(d)), ed.id


def test_helpers():
    assert external_host("db.pay.svc", "X_HOST") is None
    assert external_host("localhost:5432", "DB_HOST") is None
    assert external_host("api.example.test:443", "API_HOST") == "api.example.test"
    assert external_host("api.example.test", "NAME") is None
    assert category_hint("X", "alerts.example.test") == "alerts"
    assert category_hint("X", "api.example.test") is None


def test_idempotent(plain):
    a, b = run(plain), run(plain)
    strip = lambda r: [(x.id, x.confidence, x.props) for x in r.nodes + r.edges]
    assert strip(a) == strip(b)


def make_kustomize(root):
    w(root, "deploy/base/kustomization.yaml", "resources: [deploy.yaml]\n")
    w(root, "deploy/base/deploy.yaml", """\
        apiVersion: apps/v1
        kind: Deployment
        metadata: {name: web, labels: {app: web}}
        spec:
          replicas: 1
          template:
            metadata: {labels: {app: web}}
            spec:
              containers:
                - {name: web, image: "web:base", env: [{name: ALERT_URL, value: "https://alerts.example.test"}]}
        """)
    for env, reps in (("qa", 2), ("prod", 5)):
        w(root, f"deploy/overlays/{env}/kustomization.yaml", f"""\
            resources: [../../base]
            namespace: web-{env}
            namePrefix: {env}-
            commonLabels: {{stability: {env}}}
            images: [{{name: web, newTag: v9}}]
            patches:
              - target: {{kind: Deployment, name: web}}
                patch: |-
                  - op: replace
                    path: /spec/replicas
                    value: {reps}
            """)


def test_kustomize_overlays(tmp_path):
    make_kustomize(tmp_path)
    r = run(tmp_path)
    n, e = by_id(r.nodes), by_id(r.edges)
    assert set(k for k in n if k.startswith("deployment:")) == {"deployment:web@qa", "deployment:web@prod"}
    p = n["deployment:web@prod"].props
    assert p["namespace"] == "web-prod" and p["replicas"] == 5 and p["images"] == ["web:v9"]
    assert p["workload_name"] == "prod-web" and p["render"] == "kustomize"
    assert n["deployment:web@qa"].props["replicas"] == 2
    de = e["deployed_as:application:web>deployment:web@qa"]
    assert de.props["labels"]["stability"] == "qa"
    assert "alerts_to:application:web>connector:alerts.example.test" in e
    assert len([k for k in n if k.startswith("application:")]) == 1  # base is not emitted separately


def make_helm(root):
    w(root, "charts/svc/Chart.yaml", "apiVersion: v2\nname: svc\nversion: 0.1.0\n")
    w(root, "charts/svc/values.yaml", """\
        replicaCount: 1
        image: {repository: registry.example.test/svc, tag: "1.0"}
        env: {SEARCH_URL: "https://search.example.test"}
        """)
    w(root, "charts/svc/values-prod.yaml", "replicaCount: 4\nnamespace: svc-prod\ningress: {hosts: [svc.example.test]}\n")
    w(root, "charts/svc/templates/deploy.yaml", "kind: Deployment\nmetadata:\n  name: {{ .Release.Name }}\n")


def test_helm_values_only_fallback(tmp_path):
    make_helm(tmp_path)
    r = run(tmp_path, helm_runner=lambda d, v: None)
    n = by_id(r.nodes)
    dep = n["deployment:svc@prod"]
    assert dep.confidence == 0.75 and dep.props["render"] == "helm-values"
    assert dep.props["replicas"] == 4 and dep.props["namespace"] == "svc-prod"
    assert dep.props["images"] == ["registry.example.test/svc:1.0"]
    assert dep.props["ingress_hosts"] == ["svc.example.test"]
    assert "connector:search.example.test" in n and n["connector:search.example.test"].confidence <= 0.75
    # templates with {{ }} are never parsed as plain k8s YAML
    assert [k for k in n if k.startswith("deployment:")] == ["deployment:svc@prod"]


def test_helm_rendered(tmp_path):
    make_helm(tmp_path)
    rendered = """\
apiVersion: apps/v1
kind: Deployment
metadata: {name: svc, namespace: rendered-ns, labels: {app.kubernetes.io/name: svc}}
spec:
  replicas: 7
  template:
    metadata: {labels: {app.kubernetes.io/name: svc}}
    spec: {containers: [{name: c, image: "svc:r"}]}
"""
    calls = []

    def runner(chart_dir, values):
        calls.append([v.name for v in values])
        return rendered

    r = run(tmp_path, helm_runner=runner)
    dep = by_id(r.nodes)["deployment:svc@prod"]
    assert dep.confidence == 0.95 and dep.props["render"] == "helm-template" and dep.props["replicas"] == 7
    assert ["values.yaml", "values-prod.yaml"] in calls


def test_incremental(plain):
    make_kustomize(plain)
    only = run(plain, ["k8s/prod/deploy.yaml"])
    assert all("web" not in n.id for n in only.nodes)
    assert "deployment:payments-api@prod" in by_id(only.nodes)
    none = run(plain, ["README.md"])
    assert none.nodes == [] and none.edges == []
    base_changed = run(plain, ["deploy/base/deploy.yaml"])
    assert {"deployment:web@qa", "deployment:web@prod"} <= set(by_id(base_changed.nodes))


def test_supports_and_discovery(tmp_path, plain):
    ctx = build_repo_context(plain, name="Demo")
    assert ManifestScanner().supports(ctx)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "x.py").write_text("a=1\n")
    assert not ManifestScanner().supports(build_repo_context(empty, name="Empty"))
    assert "k8s-manifests" in [s.name for s in discover().list()]


def test_templated_yaml_skipped(tmp_path):
    w(tmp_path, "tpl/x.yaml", "kind: Deployment\nmetadata:\n  name: {{ foo }}\n")
    r = run(tmp_path)
    assert r.nodes == []
