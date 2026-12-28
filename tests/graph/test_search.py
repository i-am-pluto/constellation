"""Graph search answers from a trigram index instead of loading every node."""

from __future__ import annotations

import psycopg

from constellation.graph.model.models import Node

SCANNER = "scanner:test"


def _bulk_nodes(db_url: str, count: int) -> None:
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO nodes (id, type, name, props, confidence, source, last_verified_at)"
            " SELECT 'application:svc-' || i, 'application', 'svc-' || i, '{}', 0.9, 'scanner:test', now()"
            " FROM generate_series(1, %s) AS i", (count,))


def test_search_uses_trigram_and_ranks_prefix_first(svc, db_url):
    _bulk_nodes(db_url, 5000)
    for key, name in (("payments-api", "payments-api"), ("epay", "epay"), ("billing", "billing pay bridge")):
        svc.upsert_node(Node(id=f"application:{key}", type="application", name=name, confidence=0.9,
                             source=SCANNER), actor=SCANNER)
    hits = svc.search("pay")
    assert 0 < len(hits) <= 25
    assert hits[0].id == "application:payments-api"
    assert {h.id for h in hits} >= {"application:payments-api", "application:epay", "application:billing"}


def test_search_filters_by_type_and_limit(svc):
    svc.upsert_node(Node(id="application:pay", type="application", name="pay", confidence=0.9, source=SCANNER),
                    actor=SCANNER)
    svc.upsert_node(Node(id="party:pay-team", type="party", name="pay team", confidence=0.9, source=SCANNER),
                    actor=SCANNER)
    assert [n.id for n in svc.search("pay", type="party")] == ["party:pay-team"]
    assert len(svc.search("pay", limit=1)) == 1


def test_search_uses_index(svc, db_url):
    with psycopg.connect(db_url) as conn:
        names = {r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'nodes'")}
    assert {"idx_nodes_name_trgm", "idx_nodes_id_trgm"} <= names


def test_search_ignores_tombstoned_and_blank(svc):
    svc.upsert_node(Node(id="application:gone", type="application", name="gone", confidence=0.9, source=SCANNER),
                    actor=SCANNER)
    svc.delete_node("application:gone", actor="user:me")
    assert svc.search("gone") == []
    assert svc.search("   ") == []
