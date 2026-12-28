"""Apply a person's answer to the graph (as a user write) and say how the question ends."""

from __future__ import annotations

from constellation.graph.model.models import Edge, Node
from constellation.graph.model.privacy import GraphGrantStore
from constellation.graph.model.service import GraphService
from constellation.workflows.questions.models import Answer, Question, QuestionStatus


def apply_answer(graph: GraphService, q: Question, ans: Answer) -> tuple[Node | Edge | None, QuestionStatus]:
    """Raises ValueError (bad edit value) or GraphValidationError; writes nothing to the question itself."""
    if q.id.startswith("grant:"):
        return _answer_grant(graph, q, ans)
    if q.proposed.get("mode") == "missing_edge":
        return _answer_gap(graph, q, ans)
    if q.proposed.get("mode") == "bind_vendor":
        return _answer_bind(graph, q, ans)
    if q.id.startswith("ask:"):
        return _answer_ask(graph, q, ans)
    target = graph.apply_user_answer(q.subject_id, ans.action, ans.value, user_id=ans.answered_by)
    return target, QuestionStatus.ANSWERED


def _answer_grant(graph: GraphService, q: Question, ans: Answer) -> tuple[Node | None, QuestionStatus]:
    """Privacy opt-in `grant:<source>`: accept records a user grant; reject keeps the source denied."""
    if ans.action == "reject":
        return None, QuestionStatus.DISMISSED
    GraphGrantStore(graph).grant(q.subject_id, by=ans.answered_by)
    return graph.get_node(GraphGrantStore(graph).subject_id), QuestionStatus.ANSWERED


def _answer_ask(graph: GraphService, q: Question, ans: Answer) -> tuple[Node | Edge | None, QuestionStatus]:
    """A question an agent asked. Text answers are only recorded (the agent reads them later); when the
    question proposed a node or edge ({"node": {...}} or {"edge": {...}}), accept writes it as a user fact
    and an edit with {"node"|"edge": {...}} writes the corrected one."""
    if ans.action == "reject":
        return None, QuestionStatus.DISMISSED
    kind = _proposed_kind(q)
    if kind is None:
        if ans.action == "edit" and not ans.value:
            raise ValueError("an answer needs value: the text")
        return None, QuestionStatus.ANSWERED
    spec = q.proposed[kind]
    if ans.action == "edit":
        if not isinstance(ans.value, dict) or not isinstance(ans.value.get(kind), dict):
            raise ValueError(f"edit needs value {{'{kind}': {{...}}}}")
        spec = ans.value[kind]
    return graph.upsert_user_fact(kind, spec, by=ans.answered_by), QuestionStatus.ANSWERED


def _proposed_kind(q: Question) -> str | None:
    """What an asked question proposed to write, if anything."""
    return next((kind for kind in ("edge", "node") if isinstance(q.proposed.get(kind), dict)), None)


def _answer_bind(graph: GraphService, q: Question, ans: Answer) -> tuple[Node | Edge | None, QuestionStatus]:
    if ans.action == "reject":  # remembered: the dismissed id is never asked again
        return None, QuestionStatus.DISMISSED
    if ans.action != "accept":
        raise ValueError("accept or reject this question")
    node = graph.get_node(q.subject_id)
    if node is None:
        raise ValueError(f"{q.subject_id} is no longer in the graph")
    spec = {"id": node.id, "type": node.type, "name": node.name,
            "props": {**node.props, "vendor_id": q.proposed["vendor_id"]}}
    return graph.upsert_user_fact("node", spec, by=ans.answered_by), QuestionStatus.ANSWERED


def _answer_gap(graph: GraphService, q: Question, ans: Answer) -> tuple[Edge | None, QuestionStatus]:
    if ans.action == "reject":  # "no such thing / not applicable": nothing to tombstone, never re-ask
        return None, QuestionStatus.DISMISSED
    p = q.proposed
    value = ans.value or {}
    dst = value.get("dst") if ans.action == "edit" else p.get("dst")
    if not dst:
        raise ValueError("this question has no suggestion: use edit with value {'dst': <node id>}")
    props = value.get("props", {}) if ans.action == "edit" else {}
    src, dst_ = (dst, q.subject_id) if p["direction"] == "in" else (q.subject_id, dst)
    edge = Edge(type=p["edge_type"], src=src, dst=dst_, props=props, confidence=1.0,
                source=f"user:{ans.answered_by}")
    return graph.upsert_edge(edge, actor=edge.source), QuestionStatus.ANSWERED
