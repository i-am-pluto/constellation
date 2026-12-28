from datetime import datetime, timedelta, timezone

import pytest

from constellation.graph.model.models import CodeFact, Edge, EdgeType, Node, NodeType
from constellation.graph.model.exceptions import GraphValidationError

SC, SC2, MODEL, USER = "scanner:k8s", "scanner:other", "model:m1", "user:alice"


def app(name="a", *, source=SC, conf=0.9, props=None, **kw):
    return Node(id=f"application:{name}", type=NodeType.APPLICATION, name=name, props=props or {},
                confidence=conf, source=source, **kw)


def repo(name="r", source=SC):
    return Node(id=f"repository:{name}", type=NodeType.REPOSITORY, name=name, confidence=0.9, source=source)


def actions(svc, target):
    return [e.action for e in svc.events(target_id=target)]


def test_create_writes_event_and_idempotent_reupsert(svc):
    svc.upsert_node(app(props={"x": 1}), actor=SC)
    t0 = svc.get_node("application:a").last_verified_at
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    svc.upsert_node(app(props={"x": 1}, last_verified_at=later), actor=SC)
    n = svc.get_node("application:a")
    assert n.last_verified_at > t0 and n.props == {"x": 1}
    assert len(svc.list_nodes()) == 1
    assert actions(svc, "application:a") == ["create"]  # refresh-only adds no event


def test_user_write_forces_conf_lock_and_replaces_props(svc):
    svc.upsert_node(app(props={"a": 1, "b": 2}), actor=SC)
    n = svc.upsert_node(app(source=USER, conf=0.2, props={"c": 3}), actor=USER)
    assert (n.confidence, n.locked, n.source, n.props) == (1.0, True, USER, {"c": 3})
    assert svc.get_node("application:a").props == {"c": 3}


def test_user_beats_scanner_then_scanner_cannot_overwrite(svc):
    svc.upsert_node(app(props={"v": "scan"}), actor=SC)
    svc.upsert_node(app(source=USER, props={"v": "user"}), actor=USER)
    out = svc.upsert_node(app(props={"v": "scan2"}, conf=0.95), actor=SC)
    assert out.props == {"v": "user"}
    assert svc.get_node("application:a").props == {"v": "user"}
    assert actions(svc, "application:a") == ["create", "lock"]


def test_lower_rank_ignored(svc):
    svc.upsert_node(app(props={"v": 1}), actor=SC)
    svc.upsert_node(app(source=MODEL, conf=0.99, props={"v": 2}), actor="model:m1")
    n = svc.get_node("application:a")
    assert n.source == SC and n.props == {"v": 1}


def test_higher_rank_replaces_props(svc):
    svc.upsert_node(app(source=MODEL, conf=0.5, props={"a": 1}), actor=MODEL)
    svc.upsert_node(app(props={"b": 2}), actor=SC)
    n = svc.get_node("application:a")
    assert n.source == SC and n.props == {"b": 2}


def test_equal_rank_wins_with_shallow_props_merge(svc):
    svc.upsert_node(app(props={"a": 1, "b": 1}), actor=SC)
    svc.upsert_node(app(source=SC2, conf=0.8, props={"b": 2, "c": 3}), actor=SC2)
    n = svc.get_node("application:a")
    assert n.source == SC2 and n.confidence == 0.8 and n.props == {"a": 1, "b": 2, "c": 3}


def test_tombstone_not_resurrected_by_scanner_but_restorable_by_user(svc):
    svc.upsert_node(app(), actor=SC)
    svc.delete_node("application:a", actor=SC)
    assert svc.get_node("application:a") is None
    svc.upsert_node(app(conf=0.99), actor=SC)
    assert svc.get_node("application:a") is None
    svc.upsert_node(app(source=USER), actor=USER)
    n = svc.get_node("application:a")
    assert n is not None and not n.tombstoned and n.locked
    assert actions(svc, "application:a") == ["create", "tombstone", "restore"]


def test_delete_only_tombstones_row_remains(store, svc):
    svc.upsert_node(app(), actor=SC)
    svc.delete_node("application:a", actor=SC)
    assert store.get_node("application:a", include_tombstoned=True).tombstoned
    with pytest.raises(KeyError):
        svc.delete_node("application:nope", actor=SC)


def test_locked_only_changeable_by_user(svc):
    svc.upsert_node(app(source=USER), actor=USER)
    svc.delete_node("application:a", actor=SC)
    assert svc.get_node("application:a") is not None
    svc.delete_node("application:a", actor=USER)
    assert svc.get_node("application:a") is None


def test_apply_user_answer_accept_edit_reject(svc):
    svc.upsert_node(app(conf=0.6, props={"a": 1}), actor=SC)
    n = svc.apply_user_answer("application:a", "accept", None, user_id="alice")
    assert (n.confidence, n.locked, n.source, n.props) == (1.0, True, USER, {"a": 1})
    n = svc.apply_user_answer("application:a", "edit", {"z": 9}, user_id="alice")
    assert n.props == {"z": 9}
    n = svc.apply_user_answer("application:a", "reject", None, user_id="alice")
    assert n.tombstoned
    svc.upsert_node(app(conf=0.99), actor=SC)
    assert svc.get_node("application:a") is None
    assert "reject" in actions(svc, "application:a")
    assert svc.apply_user_answer("application:zzz", "accept", None, user_id="alice") is None


# ------------------------------------------------------------ edges

def test_edge_validation_against_db_registry(svc):
    svc.upsert_node(app(), actor=SC)
    svc.upsert_node(repo(), actor=SC)
    ok = Edge(type=EdgeType.CONTAINS, src="repository:r", dst="application:a", confidence=0.9, source=SC)
    assert svc.upsert_edge(ok, actor=SC).id == "contains:repository:r>application:a"
    bad = Edge(type=EdgeType.CONTAINS, src="application:a", dst="repository:r", confidence=0.9, source=SC)
    with pytest.raises(GraphValidationError):
        svc.upsert_edge(bad, actor=SC)
    missing = Edge(type=EdgeType.DEPENDS_ON, src="application:a", dst="application:ghost", confidence=0.9, source=SC)
    with pytest.raises(GraphValidationError):
        svc.upsert_edge(missing, actor=SC)


def test_edge_merge_and_tombstone(svc):
    svc.upsert_node(app("a"), actor=SC)
    svc.upsert_node(app("b"), actor=SC)
    e = lambda **kw: Edge(type=EdgeType.DEPENDS_ON, src="application:a", dst="application:b",
                          **{"confidence": 0.9, "source": SC, **kw})
    svc.upsert_edge(e(props={"p": 1}), actor=SC)
    svc.upsert_edge(e(source=MODEL, props={"p": 2}), actor=MODEL)
    assert svc.get_edge(e().id).props == {"p": 1}
    svc.delete_edge(e().id, actor=SC)
    svc.upsert_edge(e(), actor=SC)
    assert svc.get_edge(e().id) is None
    assert len(svc.list_edges()) == 0
    assert actions(svc, e().id) == ["create", "tombstone"]


def test_event_written_in_same_transaction_as_write(store, svc):
    # a failing write (FK violation: node missing) must leave no event behind
    bad = Edge(type=EdgeType.DEPENDS_ON, src="application:x", dst="application:y", confidence=0.9, source=SC)
    with pytest.raises(Exception):
        store.put_edge(bad, actor=SC)
    assert store.events() == []


# ------------------------------------------------------------ code facts

def test_code_facts_merge(svc):
    svc.upsert_node(repo(), actor=SC)
    f = lambda **kw: CodeFact(repo_id="repository:r", kind="symbol", key="Main.run",
                              **{"confidence": 0.9, "source": SC, **kw})
    assert svc.upsert_code_facts([f(path="a.py")], actor=SC) == 1
    svc.upsert_code_facts([f(path="b.py", source=MODEL)], actor=MODEL)
    assert svc.store.list_code_facts("repository:r")[0].path == "a.py"
    svc.upsert_code_facts([f(path="a.py", source=USER)], actor=USER)
    cf = svc.store.list_code_facts("repository:r", kind="symbol")[0]
    assert cf.locked and cf.confidence == 1.0
    with pytest.raises(GraphValidationError):
        svc.upsert_code_facts([CodeFact(repo_id="repository:none", kind="symbol", key="k", confidence=0.9, source=SC)], actor=SC)
