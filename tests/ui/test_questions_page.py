from fastapi.testclient import TestClient

from constellation.api.routers import pages_questions as pq

from constellation.api.app import create_app
from constellation.api.routers import questions as qrouter
from constellation.questions.models import Question, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound


class FakeQuestions:
    def __init__(self, qs):
        self.qs = {q.id: q for q in qs}
        self.answers = []
        self.regenerated = 0
        self.fail = None

    def list_questions(self, *, group=None, status=None):
        return [q for q in self.qs.values() if status is None or q.status == status]

    def get(self, qid):
        if qid not in self.qs:
            raise QuestionNotFound(qid)
        return self.qs[qid]

    def answer(self, ans):
        q = self.qs.get(ans.question_id)
        if q is None:
            raise QuestionNotFound(ans.question_id)
        if q.status != QuestionStatus.OPEN:
            raise QuestionClosed(q.id)
        if self.fail:
            raise ValueError(self.fail)
        self.answers.append(ans)
        self.qs[q.id] = q.model_copy(update={"status": QuestionStatus.ANSWERED})
        return self.qs[q.id], None

    def regenerate(self):
        self.regenerated += 1
        return self.list_questions(status=QuestionStatus.OPEN)


def Q(i, group, mode, subject="application:pay", **p):
    return Question(id=i, group=group, subject_id=subject, text=f"text {i}", confidence=0.5,
                    proposed={"mode": mode, **p})


QS = [
    Q("gap:a:logs_in", "application:pay/connectors", "missing_edge", dst="connector:logs1"),
    Q("gap:a:alerts_to", "application:pay/connectors", "missing_edge"),
    Q("confirm:edge", "application:pay/facts", "confirm", subject="owned_by:application:pay>party:t",
      props={"k": "v"}),
]


SESSION = [
    Question(id="ask:job1:1", group="application:pay/session", subject_id="application:pay", text="Is team-pay the owner?",
             confidence=0.6, proposed={"_kind": "confirm_fact", "edge": {"type": "owned_by", "src": "application:pay",
                                                                         "dst": "party:team-pay"}}),
    Question(id="ask:job1:2", group="application:pay/session", subject_id="application:pay", text="Which channel?",
             proposed={"_kind": "free_text"}),
    Question(id="ask:job1:3", group="application:pay/session", subject_id="private-wiki", text="May I read it?",
             proposed={"_kind": "privacy_grant", "source": "knowledge_docs/private-wiki"}),
]


def setup(qs=QS, monkeypatch=None):
    fake = FakeQuestions(qs)
    app = create_app()
    app.dependency_overrides[qrouter.get_question_service] = lambda: fake
    app.dependency_overrides[qrouter.get_graph_service] = lambda: None
    for dep in (pq.get_session_jobs, pq.get_event_log, pq.get_broker):
        app.dependency_overrides[dep] = lambda: None
    calls = []
    if monkeypatch:
        monkeypatch.setattr(pq, "answer_session", lambda job, body, **kw: calls.append((job, body)))
    fake.session_calls = calls
    return TestClient(app), fake


def test_page_groups_counts_and_links():
    c, _ = setup()
    html = c.get("/questions").text
    assert html.count('class="qgroup panel"') == 1 and "application:pay" in html  # grouped by application
    assert 'id="qtotal">3<' in html
    assert "connector:logs1" in html and "a view of the same questions" in html.lower()
    assert "/graph?root=application%3Apay&amp;focus=application%3Apay" in html
    assert pq._node_id("owned_by:application:pay>party:t") == "application:pay"
    assert "Open session" not in html and "tailwind" not in html.lower() and "px-4" not in html
    assert "hx-post=\"/questions/answer\"" in html and ">Accept<" in html and ">Reject<" in html and ">Edit<" in html


def test_regenerate_hidden_by_default_and_posts():
    c, fake = setup()
    assert 'id="regen" hidden' in c.get("/questions").text
    assert 'id="regen" hidden' not in c.get("/questions?tools=1").text
    r = c.post("/questions/regenerate")
    assert r.status_code == 200 and fake.regenerated == 1 and "application:pay" in r.text


def test_accept_updates_group_and_total():
    c, fake = setup()
    r = c.post("/questions/answer", data={"id": "gap:a:logs_in", "group": "application:pay",
                                          "mode": "missing_edge", "action": "accept"})
    assert r.status_code == 200
    assert fake.answers[0].action == "accept" and fake.answers[0].value is None
    assert 'class="badge low">2 open<' in r.text and "gap:a:logs_in" not in r.text
    assert 'id="qtotal"' in r.text and ">2<" in r.text


def test_reject_last_in_group_shows_empty():
    c, fake = setup([QS[2]])
    r = c.post("/questions/answer", data={"id": "confirm:edge", "group": "application:pay",
                                          "mode": "confirm", "action": "reject"})
    assert fake.answers[0].action == "reject"
    assert "No questions here." in r.text


def test_edit_missing_edge_sends_dst_and_props():
    c, fake = setup()
    c.post("/questions/answer", data={"id": "gap:a:alerts_to", "group": "application:pay",
                                      "mode": "missing_edge", "action": "edit",
                                      "dst": "connector:pager", "props": '{"routing_key": "x"}'})
    assert fake.answers[0].value == {"dst": "connector:pager", "props": {"routing_key": "x"}}


def test_edit_confirm_sends_props():
    c, fake = setup()
    c.post("/questions/answer", data={"id": "confirm:edge", "group": "application:pay",
                                      "mode": "confirm", "action": "edit", "props": '{"a": 1}'})
    assert fake.answers[0].value == {"a": 1}


def test_edit_errors_shown_inline_and_question_stays():
    c, fake = setup()
    r = c.post("/questions/answer", data={"id": "gap:a:alerts_to", "group": "application:pay",
                                          "mode": "missing_edge", "action": "edit", "dst": ""})
    assert "enter the node id" in r.text and "gap:a:alerts_to" in r.text and not fake.answers
    r = c.post("/questions/answer", data={"id": "confirm:edge", "group": "application:pay",
                                          "mode": "confirm", "action": "edit", "props": "{bad"})
    assert "not valid JSON" in r.text
    fake.fail = "this question has no suggestion"
    r = c.post("/questions/answer", data={"id": "gap:a:alerts_to", "group": "application:pay",
                                          "mode": "missing_edge", "action": "accept"})
    assert r.status_code == 200 and "no suggestion" in r.text


def test_no_suggestion_hides_accept_and_offers_collapsed_edit():
    # D-32: the edit form stays behind the Edit button (collapsed) instead of being permanently open.
    c, _ = setup([QS[1]])
    html = c.get("/questions").text
    assert 'value="accept"' not in html and '<details class="qedit">' in html and '<details class="qedit" open>' not in html
    assert ">Edit<" in html and "Press Edit to say which node to link" in html
    assert "0.50 low" not in html and "badge low\">0.5" not in html  # D-35: gaps carry no confidence badge


def test_bad_action_400():
    c, _ = setup()
    assert c.post("/questions/answer", data={"id": "x", "action": "nope"}).status_code == 400


def all_qs():
    return QS + SESSION


def test_filters_status_and_type():
    c, fake = setup(all_qs())
    fake.qs["gap:a:logs_in"] = fake.qs["gap:a:logs_in"].model_copy(update={"status": QuestionStatus.ANSWERED})
    assert "gap:a:logs_in" not in c.get("/questions").text
    html = c.get("/questions?status=answered").text
    assert "gap:a:logs_in" in html and "qanswered" in html and "confirm:edge" not in html
    assert "gap:a:logs_in" in c.get("/questions?status=all").text
    html = c.get("/questions?type=gaps").text
    assert "gap:a:alerts_to" in html and "confirm:edge" not in html and "ask:job1:1" not in html
    assert "confirm:edge" in c.get("/questions?type=confirmations").text
    html = c.get("/questions?type=privacy").text
    assert "ask:job1:3" in html and "ask:job1:1" not in html
    html = c.get("/questions?type=session").text
    assert "ask:job1:1" in html and "ask:job1:2" in html and "ask:job1:3" not in html and "gap:a" not in html


def test_htmx_filter_returns_partial_and_empty_states():
    c, _ = setup(QS)
    r = c.get("/questions?type=session", headers={"HX-Request": "true"})
    assert "<html" not in r.text and "No questions match these filters." in r.text
    c, _ = setup([])
    assert "No open questions. Everything on the graph is confirmed or answered." in c.get("/questions").text


def test_session_question_row_has_both_links_and_chips():
    c, _ = setup(all_qs())
    html = c.get("/questions?type=session").text
    assert "/onboard?session=job1" in html
    assert "/graph?root=application%3Apay&amp;focus=application%3Apay" in html
    assert "chip-model" in html and "owned_by: application:pay &gt; party:team-pay" in html
    assert 'class="badge low">0.60 low<' in html


def test_session_question_answer_goes_through_session_route(monkeypatch):
    c, fake = setup(all_qs(), monkeypatch)
    r = c.post("/questions/answer", data={"id": "ask:job1:1", "group": "application:pay", "action": "accept"})
    assert r.status_code == 200 and not fake.answers
    job, body = fake.session_calls[0]
    assert job == "job1" and body.question_id == "ask:job1:1" and body.action == "accept" and body.value is None
    c.post("/questions/answer", data={"id": "ask:job1:1", "group": "application:pay", "action": "edit",
                                      "props": '{"edge": {"type": "owned_by"}}'})
    assert fake.session_calls[1][1].value == {"edge": {"type": "owned_by"}}
    c.post("/questions/answer", data={"id": "ask:job1:2", "group": "application:pay", "action": "accept",
                                      "text": " #alerts "})
    assert fake.session_calls[2][1].value == "#alerts" and fake.session_calls[2][1].action == "accept"


def test_graph_question_answer_does_not_use_session_route(monkeypatch):
    c, fake = setup(all_qs(), monkeypatch)
    c.post("/questions/answer", data={"id": "confirm:edge", "group": "application:pay", "mode": "confirm",
                                      "action": "accept"})
    assert fake.answers and not fake.session_calls


def test_session_route_error_shown_inline(monkeypatch):
    from fastapi import HTTPException

    c, fake = setup(all_qs(), monkeypatch)

    def boom(job, body, **kw):
        raise HTTPException(422, {"code": "bad_answer", "message": "a free_text answer needs value: the text"})

    monkeypatch.setattr(pq, "answer_session", boom)
    r = c.post("/questions/answer", data={"id": "ask:job1:2", "group": "application:pay", "action": "accept"})
    assert "needs value" in r.text and "ask:job1:2" in r.text


def test_answered_row_collapses_and_keeps_links():
    c, fake = setup(QS)
    r = c.post("/questions/answer", data={"id": "gap:a:logs_in", "group": "application:pay", "mode": "missing_edge",
                                          "action": "accept", "status": "all", "type": "all"})
    assert '<details class="qrow qanswered card"' in r.text and " open" not in r.text.split("qanswered")[1].split(">")[0]
    assert "Show on graph" in r.text
