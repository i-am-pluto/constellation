import psycopg

from constellation.graph.model.edge_type_registry import EDGE_TYPE_REGISTRY


def test_db_registry_matches_python_registry(db_url):
    with psycopg.connect(db_url) as c:
        types = {r[0] for r in c.execute("SELECT name FROM edge_types")}
        pairs = {(r[0], r[1], r[2]) for r in c.execute("SELECT edge_type, src_type, dst_type FROM edge_type_pairs")}
    want_pairs = {(t.value, s.value, d.value) for t, spec in EDGE_TYPE_REGISTRY.items() for s, d in spec.allowed}
    assert types == {t.value for t in EDGE_TYPE_REGISTRY}
    assert len(types) == 19
    assert pairs == want_pairs
