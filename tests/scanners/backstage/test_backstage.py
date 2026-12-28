from __future__ import annotations

from constellation.graph.scanners.backstage.parse import parse_catalog
from constellation.graph.scanners.backstage.scanner import BackstageScanner
from constellation.graph.scanners.registry import discover
from constellation.graph.scanners.walker import build_repo_context

CATALOG = """
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: payments-api
  description: Fake payments service
  annotations:
    github.com/project-slug: example-org/payments-api
    jira/project-key: PAY
    pagerduty.com/service-id: PFAKE01
    pagerduty.com/integration-key: not-a-real-key
    slack.com/channel: payments-dev
    example.com/custom: keepme
spec:
  type: service
  lifecycle: production
  owner: group:default/team-a
  system: billing
  dependsOn: [component:ledger, "resource:default/orders-db"]
  consumesApis: [ledger-api]
  providesApis: [payments-rest]
---
apiVersion: backstage.io/v1alpha1
kind: System
metadata: {name: billing, description: Billing system}
spec: {owner: team-a}
---
apiVersion: backstage.io/v1alpha1
kind: API
metadata: {name: payments-rest}
spec: {type: openapi, lifecycle: production, owner: team-a}
---
apiVersion: backstage.io/v1alpha1
kind: Group
metadata: {name: team-a}
spec: {type: team, children: []}
---
apiVersion: backstage.io/v1alpha1
kind: User
metadata: {name: alex}
spec:
  memberOf: [team-a]
  profile: {email: alex@example.invalid, displayName: Alex Fakename}
"""


def run(text=CATALOG):
    return parse_catalog(text, "catalog-info.yaml", "repository:demo")


def test_nodes_and_edges():
    r = run()
    nodes = {n.id: n for n in r.nodes}
    edges = {e.id: e for e in r.edges}
    app = nodes["application:payments-api"]
    assert app.confidence == 0.9 and app.source == "scanner:backstage"
    assert app.props["catalog_file"] == "catalog-info.yaml" and app.props["system"] == "billing"
    assert app.props["system_description"] == "Billing system"
    assert app.props["annotations"]["example.com/custom"] == "keepme"
    assert nodes["application:api/payments-rest"].props["backstage_kind"] == "api"
    assert nodes["party:team-a"].props["kind"] == "team" and nodes["party:team-a"].confidence == 0.9
    assert nodes["party:alex"].props["kind"] == "person"
    assert "Fakename" not in str(nodes["party:alex"].props) and "example.invalid" not in str(r)
    assert "contains:repository:demo>application:payments-api" in edges
    assert "owned_by:application:payments-api>party:team-a" in edges
    for dst in ("application:ledger", "application:resource/orders-db", "application:api/ledger-api"):
        assert f"depends_on:application:payments-api>{dst}" in edges
    assert "called_by:application:payments-api>application:api/payments-rest" in edges


def test_connector_hints_lower_confidence_and_no_secrets():
    r = run()
    edges = {e.id: e for e in r.edges}
    h = edges["tracked_in:application:payments-api>connector:jira"]
    assert h.confidence < 0.9 and h.props["scope"] == {"project_key": "PAY"}
    assert "alerts_to:application:payments-api>connector:pagerduty" in edges
    assert "notifies_via:application:payments-api>connector:slack" in edges
    assert "hosted_in:repository:demo>connector:github" in edges
    app = next(n for n in r.nodes if n.id == "application:payments-api")
    assert app.props["annotations"]["pagerduty.com/integration-key"] == "[redacted]"
    assert "not-a-real-key" not in str(r)


def test_idempotent_and_bad_yaml():
    a, b = run(), run()
    assert sorted(n.id for n in a.nodes) == sorted(n.id for n in b.nodes)
    assert sorted(e.id for e in a.edges) == sorted(e.id for e in b.edges)
    assert run("kind: [unclosed").nodes == []


def test_scanner_full_and_incremental(tmp_path):
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "catalog-info.yaml").write_text(CATALOG)
    (tmp_path / "other.yaml").write_text("kind: Component\nmetadata: {name: x}\n")
    ctx = build_repo_context(tmp_path, name="demo")
    s = BackstageScanner()
    assert s.supports(ctx)
    full = s.scan(ctx)
    assert any(n.id == "application:payments-api" for n in full.nodes)
    assert next(e for e in full.edges if e.type == "contains").props["catalog_file"] == "svc/catalog-info.yaml"
    assert s.scan(ctx, ["other.yaml", "gone/catalog-info.yaml"]).nodes == []
    assert s.scan(ctx, ["svc/catalog-info.yaml"]).nodes


def test_discovered():
    assert "backstage" in [s.name for s in discover().list()]
