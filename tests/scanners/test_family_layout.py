"""Scanners on a repository shaped like a small self-hosted app: Node ESM, compose.yml on an external network,
an AGENTS.md guide and a Postgres client. Fixture: fixtures/family-app (no real data)."""

from __future__ import annotations

from pathlib import Path

from constellation.graph.scanners.configs.scanner import scanners
from constellation.graph.scanners.docs.scanner import DocsScanner
from constellation.graph.scanners.walker import build_repo_context

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "family-app"


def scan_all():
    ctx = build_repo_context(FIXTURE, name="ledger")
    results = [s.scan(ctx) for s in [*scanners(), DocsScanner()] if s.supports(ctx)]
    nodes = {n.id: n for r in results for n in r.nodes}
    edges = {e.id: e for r in results for e in r.edges}
    return nodes, edges


def test_compose_yml_records_the_external_network():
    nodes, _ = scan_all()
    deployment = nodes["deployment:ledger:compose:ledger"]
    assert deployment.props["external_networks"] == ["shared-net"]


def test_agents_md_is_a_document_of_the_application():
    nodes, edges = scan_all()
    docs = [n for n in nodes.values() if n.type == "document" and n.props.get("path") == "AGENTS.md"]
    assert docs and docs[0].props["kind"] == "agent-guide"
    assert any(e.type == "documented_in" and e.dst == docs[0].id for e in edges.values())


def test_postgres_client_dependency_hints_a_database_connector():
    nodes, edges = scan_all()
    assert "connector:postgres" in nodes
    assert any(e.type == "stores_data_in" and e.dst == "connector:postgres" for e in edges.values())
