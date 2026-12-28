import pytest

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType
from constellation.graph.model.exceptions import GraphValidationError
from constellation.workflows.questions.models import Answer, QuestionStatus
from constellation.workflows.questions.exceptions import QuestionClosed, QuestionNotFound


APP = "application:pay"


def node(type_: NodeType, key: str, *, conf=0.95, source="scanner:t", **props) -> Node:
    return Node(id=f"{type_}:{key}", type=type_, name=key, props=props, confidence=conf, source=source)


def edge(type_: EdgeType, src: str, dst: str, *, conf=0.95, source="scanner:t") -> Edge:
    return Edge(type=type_, src=src, dst=dst, confidence=conf, source=source)



def seed(svc, *, with_owner=False, owner_conf=0.95):
    svc.upsert_node(node(NodeType.APPLICATION, "pay"), actor="scanner:t")
    svc.upsert_node(node(NodeType.PARTY, "team-a", kind="team"), actor="scanner:t")
    svc.upsert_node(node(NodeType.CONNECTOR, "elk", category="logs", subtype="x"), actor="scanner:t")
    if with_owner:
        svc.upsert_edge(edge(EdgeType.OWNED_BY, APP, "party:team-a", conf=owner_conf), actor="scanner:t")


def ids(qs):
    return {q.id for q in qs.list_questions(status=QuestionStatus.OPEN)}


def test_gap_found_grouped_with_suggestion(svc, qs):
    seed(svc)
    open_ = qs.regenerate()
    by_id = {q.id: q for q in open_}
    owner = by_id[f"gap:{APP}:owned_by"]
    assert owner.group == f"{APP}/owners" and owner.proposed["mode"] == "missing_edge"
    logs = by_id[f"gap:{APP}:logs_in"]
    assert logs.group == f"{APP}/connectors" and logs.proposed["dst"] == "connector:elk"
    assert f"gap:{APP}:alerts_to" in by_id and "dst" not in by_id[f"gap:{APP}:alerts_to"].proposed
    assert {q.id for q in qs.list_questions(group=f"{APP}/owners")} == {owner.id}
    assert len(qs.list_questions(group=APP)) == len(open_)


def test_regenerate_idempotent(svc, qs):
    seed(svc)
    first = ids_after(qs)
    assert ids_after(qs) == first


def ids_after(qs):
    qs.regenerate()
    return ids(qs)


def test_answered_accept_no_longer_asked(svc, qs):
    seed(svc)
    qs.regenerate()
    q, target = qs.answer(Answer(question_id=f"gap:{APP}:logs_in", action="accept", answered_by="ann"))
    assert q.status == QuestionStatus.ANSWERED
    assert target.confidence == 1.0 and target.locked and target.source == "user:ann"
    qs.regenerate()
    assert f"gap:{APP}:logs_in" not in ids(qs)
    with pytest.raises(QuestionClosed):
        qs.answer(Answer(question_id=q.id, action="accept", answered_by="ann"))


def test_edit_gap_creates_edge_and_accept_without_suggestion_fails(svc, qs):
    seed(svc)
    qs.regenerate()
    qid = f"gap:{APP}:owned_by"
    with pytest.raises(ValueError):
        qs.answer(Answer(question_id=qid, action="accept", answered_by="ann"))
    with pytest.raises(GraphValidationError):
        qs.answer(Answer(question_id=qid, action="edit", value={"dst": "party:nope"}, answered_by="ann"))
    assert qs.get(qid).status == QuestionStatus.OPEN
    _, e = qs.answer(Answer(question_id=qid, action="edit", value={"dst": "party:team-a"}, answered_by="ann"))
    assert e.id == f"owned_by:{APP}>party:team-a" and e.locked
    qs.regenerate()
    assert qid not in ids(qs)


def test_gap_reject_not_re_asked(svc, qs):
    seed(svc)
    qs.regenerate()
    q, target = qs.answer(Answer(question_id=f"gap:{APP}:owned_by", action="reject", answered_by="ann"))
    assert q.status == QuestionStatus.DISMISSED and target is None
    qs.regenerate()
    assert f"gap:{APP}:owned_by" not in ids(qs)


def test_low_confidence_confirm_edit_and_reject_not_resurrected(svc, qs):
    seed(svc, with_owner=True, owner_conf=0.4)
    eid = f"owned_by:{APP}>party:team-a"
    qs.regenerate()
    cq = f"confirm:{eid}"
    assert cq in ids(qs)
    q, target = qs.answer(Answer(question_id=cq, action="reject", answered_by="ann"))
    assert q.status == QuestionStatus.ANSWERED and target.tombstoned and target.locked
    # a rescan cannot resurrect it
    svc.upsert_edge(edge(EdgeType.OWNED_BY, APP, "party:team-a", conf=0.4), actor="scanner:t")
    assert svc.get_edge(eid) is None
    qs.regenerate()
    assert cq not in ids(qs)


def test_low_confidence_accept_and_locked_never_asked(svc, qs):
    seed(svc, with_owner=True, owner_conf=0.4)
    qs.regenerate()
    eid = f"owned_by:{APP}>party:team-a"
    qs.answer(Answer(question_id=f"confirm:{eid}", action="accept", answered_by="ann"))
    qs.regenerate()
    assert not any(i.startswith("confirm:") and eid in i for i in ids(qs))
    # a locked node with low confidence is skipped even if present
    n = node(NodeType.APPLICATION, "locked", conf=0.1)
    svc.upsert_node(n.model_copy(update={"source": "user:bob"}), actor="user:bob")
    qs.regenerate()
    assert not any("application:locked" in i and i.startswith("confirm:") for i in ids(qs))


def test_unknown_question(qs):
    with pytest.raises(QuestionNotFound):
        qs.get("nope")


def test_router_flow(svc, qs, client):
    seed(svc, with_owner=True, owner_conf=0.4)
    qs.regenerate()
    r = client.get("/api/questions", params={"group": f"{APP}/owners"})
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1 and body[0]["status"] == "open"
    qid = body[0]["id"]  # contains ':' '>' characters
    r = client.post(f"/api/questions/{qid}/answer", json={"action": "reject"})
    assert r.status_code == 200
    out = r.json()
    assert out["question"]["status"] == "answered" and out["target"]["tombstoned"] is True
    assert client.post(f"/api/questions/{qid}/answer", json={"action": "reject"}).status_code == 409
    assert client.post("/api/questions/zzz/answer", json={"action": "accept"}).status_code == 404
    assert client.post(f"/api/questions/gap:{APP}:alerts_to/answer", json={"action": "accept"}).status_code == 422
    assert client.get("/api/questions", params={"group": f"{APP}/owners"}).json() == []


def _vendor(vid, subtype):
    from constellation.integrations.vendors.models import Vendor

    return Vendor(id=vid, name=vid.title(), kind="plugin", source="/x", subtype=subtype)


BIND = "bind:connector:search:os"


def _search_cluster(svc, subtype="elasticsearch"):
    svc.upsert_node(node(NodeType.CONNECTOR, "search", category="logs", subtype=subtype), actor="scanner:t")


def test_one_matching_vendor_is_asked_and_accept_links_it(svc, qs):
    _search_cluster(svc)  # an alias of the vendor's subtype
    open_ = {q.id: q for q in qs.regenerate([_vendor("os", "opensearch"), _vendor("slack", "slack")])}
    assert open_[BIND].text == "Is connector search your vendor Os?"
    assert "vendor_id" not in svc.get_node("connector:search").props  # never linked without an answer
    q, target = qs.answer(Answer(question_id=BIND, action="accept", answered_by="ann"))
    assert q.status == QuestionStatus.ANSWERED and target.source == "user:ann"
    assert svc.get_node("connector:search").props == {"category": "logs", "subtype": "elasticsearch",
                                                       "vendor_id": "os"}


@pytest.mark.parametrize("vendors", [[], [("slack", "slack")], [("os", "opensearch"), ("os2", "opensearch")],
                                     [("mine", None)]])
def test_no_binding_question_for_zero_or_two_matches(svc, qs, vendors):
    _search_cluster(svc)
    assert not [q for q in qs.regenerate([_vendor(*v) for v in vendors]) if q.id.startswith("bind:")]


def test_rejected_binding_is_not_asked_again(svc, qs):
    _search_cluster(svc, "opensearch")
    vendors = [_vendor("os", "opensearch")]
    qs.regenerate(vendors)
    q, target = qs.answer(Answer(question_id=BIND, action="reject", answered_by="ann"))
    assert q.status == QuestionStatus.DISMISSED and target is None
    assert BIND not in {q.id for q in qs.regenerate(vendors)}
    assert "vendor_id" not in svc.get_node("connector:search").props


def _grant_q(db_url, source="slack"):
    import psycopg
    from psycopg.types.json import Jsonb

    with psycopg.connect(db_url, autocommit=True) as c:
        c.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                  " VALUES (%s,%s,%s,%s,%s,0)", (f"grant:{source}", "application:x/privacy", source, "May I?",
                                                   Jsonb({"grant": source})))
    return f"grant:{source}"


def test_privacy_grant_accept_records_user_grant_reject_stays_denied(svc, qs, db_url):
    from constellation.graph.model.privacy import GraphGrantStore
    from constellation.workflows.questions.models import Answer, QuestionStatus

    store = GraphGrantStore(svc)
    qid = _grant_q(db_url, "slack")
    q, target = qs.answer(Answer(question_id=qid, action="accept", answered_by="bob"))
    assert q.status == QuestionStatus.ANSWERED and store.is_granted("slack")
    node = svc.get_node("party:user")
    assert node.locked and node.source == "user:bob" and target.id == "party:user"

    qid2 = _grant_q(db_url, "chat")
    q2, t2 = qs.answer(Answer(question_id=qid2, action="reject", answered_by="bob"))
    assert q2.status == QuestionStatus.DISMISSED and t2 is None and not store.is_granted("chat")
    assert store.is_granted("slack")


def test_subject_filter_is_exact(svc, qs, client):
    """An application's gap count must not include questions about its children (the old group prefix did)."""
    seed(svc, with_owner=True, owner_conf=0.4)
    qs.regenerate()
    every = client.get("/api/questions").json()
    about_app = client.get("/api/questions", params={"subject_id": APP}).json()
    assert about_app and all(q["subject_id"] == APP for q in about_app)
    assert len(about_app) < len(every)


def test_regenerate_keeps_questions_it_did_not_derive(svc, qs, db_url):
    """An agent's ask: question or a grant: question stays open (and answerable) through every regenerate."""
    import psycopg
    with psycopg.connect(db_url, autocommit=True) as c:
        for qid in ("ask:job1:1", "grant:slack"):
            c.execute("INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                      " VALUES (%s, 'g', 's', 'q?', '{}', 0.5)", (qid,))
    qs.regenerate()
    assert {"ask:job1:1", "grant:slack"} <= {q.id for q in qs.list_questions(status=QuestionStatus.OPEN)}
