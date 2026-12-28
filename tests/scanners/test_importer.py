import os

import psycopg
import pytest

from constellation.graph.model.migrate import run_migrations
from constellation.graph.model.models import CodeFact, Edge, EdgeType, Node, NodeType
from constellation.graph.model.service import GraphService
from constellation.graph.model.store import PostgresGraphStore
from constellation.graph.scanners.backstage.parse import app_id as backstage_app_id
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.configs.naming import slug as config_slug
from constellation.graph.scanners.docs.scanner import subject_of
from constellation.graph.scanners.importer import canonical_app_id, canonical_slug, import_scan

DB_URL = os.environ.get(
    "T36_TEST_DATABASE_URL",
    "postgresql://postgres:constellation_test@127.0.0.1:55437/constellation_test",
)
REPO = "repository:acme"
CTX = RepoContext(root="/nonexistent", repo_id=REPO, name="acme")
USER = "user:alice"


@pytest.fixture(scope="module")
def db_url():
    try:
        run_migrations(DB_URL)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return DB_URL


@pytest.fixture
def svc(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    return GraphService(PostgresGraphStore(db_url))


def node(id_, type_=NodeType.APPLICATION, conf=0.9, src="scanner:t", name=None, **props):
    return Node(id=id_, type=type_, name=name or id_.split(":", 1)[1], confidence=conf, source=src, props=props)


def edge(t, s, d, conf=0.9, src="scanner:t"):
    return Edge(type=t, src=s, dst=d, confidence=conf, source=src)


def fact(key, path, conf=0.9, **props):
    return CodeFact(repo_id=REPO, kind="symbol", key=key, path=path, confidence=conf, source="scanner:t", props=props)


def repo_node():
    return node(REPO, NodeType.REPOSITORY)


# ------------------------------------------------------------------ slug / ids (pure)

def test_canonical_slug():
    assert canonical_slug("Payments_API") == "payments-api"
    assert canonical_slug("application:Payments.API/") == "payments-api"
    assert canonical_app_id("repository:Foo_Bar", {}) == "repository:Foo_Bar"
    assert canonical_app_id("application:api/pay", {"api-pay": "pay"}) == "application:pay"


# ------------------------------------------------------------------ importer

def test_import_idempotent_and_refreshes(svc):
    res = ScanResult(nodes=[repo_node(), node("application:a")],
                     edges=[edge(EdgeType.CONTAINS, REPO, "application:a")], code_facts=[fact("f::x", "a.py")])
    s1 = import_scan(CTX, "t", res, None, svc=svc)
    assert (s1.nodes, s1.edges, s1.code_facts, s1.errors) == (2, 1, 1, [])
    n_events = len(svc.events())
    t1 = svc.get_node("application:a").last_verified_at
    import_scan(CTX, "t", res, None, svc=svc)
    assert len(svc.events()) == n_events  # nothing changed
    assert svc.get_node("application:a").last_verified_at > t1


def test_locked_and_tombstone_respected(svc):
    import_scan(CTX, "t", ScanResult(nodes=[repo_node(), node("application:a", conf=0.9, language="java"),
                                            node("application:b")]), None, svc=svc)
    svc.apply_user_answer("application:a", "edit", {"language": "go"}, user_id="alice")
    svc.apply_user_answer("application:b", "reject", None, user_id="alice")
    import_scan(CTX, "t", ScanResult(nodes=[node("application:a", language="java"), node("application:b")]),
                None, svc=svc)
    assert svc.get_node("application:a").props == {"language": "go"}
    assert svc.get_node("application:b") is None  # still tombstoned


def test_deleted_and_changed_files_mark_stale(svc):
    import_scan(CTX, "t", ScanResult(nodes=[repo_node()],
                code_facts=[fact("a", "a.py"), fact("b", "b.py"), fact("c", "c.py")]), None, svc=svc)
    # b.py deleted, a.py changed (a re-emitted, a2 new), c.py untouched
    st = import_scan(CTX, "t", ScanResult(code_facts=[fact("a", "a.py"), fact("a2", "a.py")]),
                     ["a.py"], ["b.py"], svc=svc)
    assert st.stale_facts == 1
    facts = {f.key: f for f in svc.store.list_code_facts(REPO)}
    assert facts["b"].props["stale"] is True and facts["b"].confidence == pytest.approx(0.45)
    assert not facts["c"].props.get("stale") and facts["c"].confidence == 0.9
    # b.py comes back -> stale cleared
    import_scan(CTX, "t", ScanResult(code_facts=[fact("b", "b.py")]), ["b.py"], [], svc=svc)
    b = {f.key: f for f in svc.store.list_code_facts(REPO)}["b"]
    assert b.props["stale"] is False and b.confidence == 0.9


def test_edge_validation_error_collected(svc):
    st = import_scan(CTX, "t", ScanResult(nodes=[repo_node()],
                     edges=[edge(EdgeType.CONTAINS, REPO, "application:missing")]), None, svc=svc)
    assert st.edges == 0 and len(st.errors) == 1


# ------------------------------------------------------------------ reconcile with real scanner id forms

def test_same_service_from_treesitter_config_docs_merges(svc):
    ts_id = "application:payments_api"                      # tree-sitter: dir name lowercased
    cfg_id = f"application:{config_slug('Payments-API')}"   # configs: slug(name) keeps '_' '.' '-'
    docs_id, _ = subject_of("services/Payments_API/README.md", CTX)  # docs: dir lowercased
    assert {ts_id, cfg_id, docs_id} == {"application:payments_api", "application:payments-api"}
    other = "application:orders"
    res = ScanResult(
        nodes=[repo_node(), node(ts_id, conf=0.9, name="payments_api", language="python"),
               node(cfg_id, conf=0.95, name="Payments-API", port=8080), node(other)],
        edges=[edge(EdgeType.CONTAINS, REPO, ts_id), edge(EdgeType.CONTAINS, REPO, cfg_id, conf=0.95),
               edge(EdgeType.DEPENDS_ON, ts_id, other), edge(EdgeType.DEPENDS_ON, cfg_id, ts_id)],
    )
    st = import_scan(CTX, "t", res, None, svc=svc)
    apps = {n.id: n for n in svc.list_nodes(type=NodeType.APPLICATION)}
    assert set(apps) == {"application:payments-api", other}
    n = apps["application:payments-api"]
    assert n.name == "Payments-API" and n.confidence == 0.95  # highest confidence name
    assert n.props["aliases"] == ["application:payments_api"]
    assert n.props["language"] == "python" and n.props["port"] == 8080
    assert len(svc.list_edges(type=EdgeType.CONTAINS)) == 1
    deps = svc.list_edges(type=EdgeType.DEPENDS_ON)
    assert [(e.src, e.dst) for e in deps] == [("application:payments-api", other)]  # self-loop dropped
    assert st.renamed_ids == {"application:payments_api": "application:payments-api"}


def test_alias_table_explicit_and_from_props_and_graph(svc):
    be = backstage_app_id("api", "payments")  # application:api/payments
    assert be == "application:api/payments"
    res = ScanResult(nodes=[repo_node(), node("application:payments", conf=0.92, name="Payments"),
                            node(be, conf=0.8, name="payments-openapi")])
    # without an alias they stay distinct (slug alone does not know api/payments == payments)
    import_scan(CTX, "t", res, None, svc=svc)
    assert {n.id for n in svc.list_nodes(type=NodeType.APPLICATION)} == {"application:payments", "application:api-payments"}

    # explicit argument folds them (new graph)
    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute("TRUNCATE graph_events, code_facts, edges, nodes RESTART IDENTITY CASCADE")
    import_scan(CTX, "t", res, None, svc=svc, aliases={be: "application:payments"})
    n = svc.get_node("application:payments")
    assert n.name == "Payments" and n.props["aliases"] == [be]
    assert svc.get_node("application:api-payments") is None

    # aliases recorded in the graph are honored by a later scan from another scanner, higher-conf name kept
    import_scan(CTX, "other", ScanResult(nodes=[node(be, conf=0.5, name="low", src="scanner:other")]), None, svc=svc)
    assert svc.get_node("application:api-payments") is None
    n = svc.get_node("application:payments")
    assert n.name == "Payments" and n.props["aliases"] == [be]
