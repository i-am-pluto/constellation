from constellation.graph import queries
from constellation.graph.models import Edge, EdgeType, Node, NodeType

SC = "scanner:k8s"


def n(t, name, conf=0.9, props=None):
    return Node(id=f"{t}:{name}", type=NodeType(t), name=name, confidence=conf, source=SC, props=props or {})


def e(t, s, d, props=None, conf=0.9):
    return Edge(type=EdgeType(t), src=s, dst=d, confidence=conf, source=SC, props=props or {})


def build(svc):
    for node in (n("repository", "mono"), n("application", "pay"), n("application", "orphan", conf=0.4),
                 n("connector", "es", props={"category": "logs_search"}),
                 n("connector", "chat", props={"category": "communication"}),
                 n("party", "team-x", props={"kind": "team"})):
        svc.upsert_node(node, actor=SC)
    for edge in (e("contains", "repository:mono", "application:pay"),
                 e("logs_in", "application:pay", "connector:es", {"index": "pay-*"}),
                 e("owned_by", "application:pay", "party:team-x"),
                 e("notifies_via", "party:team-x", "connector:chat", {"channel": "#pay"})):
        svc.upsert_edge(edge, actor=SC)


def test_walk(svc):
    build(svc)
    w = queries.walk(svc, "application:pay")
    assert [r.id for r in w.repositories] == ["repository:mono"]
    assert w.log_connectors[0].node.id == "connector:es" and w.log_connectors[0].edge.props == {"index": "pay-*"}
    assert [o.id for o in w.owners] == ["party:team-x"]
    ch = w.owner_channels["party:team-x"][0]
    assert ch.node.id == "connector:chat" and ch.edge.props == {"channel": "#pay"}
    assert queries.walk(svc, "application:nope") is None


def test_low_confidence_and_missing_edge(store, svc):
    build(svc)
    svc.upsert_edge(e("depends_on", "application:pay", "application:orphan", conf=0.3), actor=SC)
    nodes, edges = queries.low_confidence(store, below=0.5)
    assert [x.id for x in nodes] == ["application:orphan"] and len(edges) == 1
    missing = queries.nodes_missing_edge(store, NodeType.APPLICATION, EdgeType.OWNED_BY)
    assert [x.id for x in missing] == ["application:orphan"]
    svc.delete_edge("owned_by:application:pay>party:team-x", actor=SC)
    assert len(queries.nodes_missing_edge(store, NodeType.APPLICATION, EdgeType.OWNED_BY)) == 2


def test_neighbors_and_subgraph(svc):
    build(svc)
    assert {x.id for _e, x in svc.neighbors("application:pay", direction="out")} == {
        "connector:es", "party:team-x"}
    sg1 = svc.subgraph("application:pay", depth=1)
    assert {x.id for x in sg1.nodes} == {"application:pay", "repository:mono", "connector:es", "party:team-x"}
    sg2 = svc.subgraph("application:pay", depth=2)
    assert "connector:chat" in {x.id for x in sg2.nodes} and len(sg2.edges) == 4
    assert svc.subgraph("application:pay", depth=2, min_conf=0.95).edges == []
