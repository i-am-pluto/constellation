"""Gap detection, question generation and answer application.

Questions come from three sources: required edges missing per completeness.json ("gap"), live
facts below the confidence threshold ("confirm") and connectors that look like one of the added vendors
("bind"). Locked facts never produce gap or confirm questions. Question ids
are deterministic, so regeneration is idempotent and an answered/dismissed question is never re-asked.
Answers are applied through GraphService as user writes.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.connectors.catalog import subtype_names
from constellation.graph.models import Edge, EdgeType, Node, NodeType, edge_id
from constellation.graph.privacy import GraphGrantStore
from constellation.graph.queries import low_confidence, nodes_missing_edge
from constellation.graph.service import GraphService
from constellation.questions.models import Answer, Question, QuestionStatus
from constellation.vendors.models import Vendor

SPEC_PATH = Path(__file__).parent / "completeness.json"
_MAX_NAME = 120


def load_spec(path: Path = SPEC_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class QuestionNotFound(KeyError):
    pass


class QuestionClosed(ValueError):
    """Question was already answered or dismissed."""


class QuestionService:
    def __init__(self, graph: GraphService, *, spec: dict[str, Any] | None = None,
                 threshold: float | None = None) -> None:
        self.graph = graph
        self.store = graph.store
        self.spec = spec or load_spec()
        self.threshold = self.spec.get("threshold", 0.7) if threshold is None else threshold

    # ------------------------------------------------------------ generation

    def regenerate(self, vendors: Sequence[Vendor] = ()) -> list[Question]:
        """Recompute the gap, confirm and bind questions (`vendors`: every added vendor). Inserts new open ones,
        drops open ones that no longer apply, and never touches answered/dismissed ones or questions it does not
        derive. Returns the open questions."""
        wanted = {q.id: q for q in self._gap_questions() + self._confirm_questions() + self._bind_questions(vendors)}
        with psycopg.connect(self.store.database_url, row_factory=dict_row) as conn:
            _insert_new(conn, wanted.values())
            # only its own kinds: agents' ask: questions and grant: questions stay open until answered
            conn.execute("DELETE FROM questions WHERE status = 'open' AND (id LIKE 'gap:%%' OR id LIKE 'confirm:%%'"
                         " OR id LIKE 'bind:%%') AND NOT (id = ANY(%s))", (list(wanted),))
        return self.list_questions(status=QuestionStatus.OPEN)

    def _gap_questions(self) -> list[Question]:
        out: list[Question] = []
        for ntype, reqs in self.spec["node_types"].items():
            for req in reqs:
                edge_type = EdgeType(req["edge"])
                for node in nodes_missing_edge(self.store, NodeType(ntype), edge_type,
                                               direction=req["direction"]):
                    # a locked node (e.g. the user-named application) can still lack required edges
                    out.append(self._gap_question(node, req))
        return out

    def _gap_question(self, node: Node, req: dict[str, Any]) -> Question:
        proposed: dict[str, Any] = {"mode": "missing_edge", "edge_type": req["edge"],
                                    "direction": req["direction"], "dst_type": req["dst_type"]}
        conf = 0.0
        cand = self._suggest(node, req)
        if cand is not None:
            proposed["dst"] = cand.id
            conf = cand.confidence
        text = req["text"].format(name=_clip(node.name))
        if cand is not None:
            text += f" Suggested: {_clip(cand.name)}."
        return Question(id=f"gap:{node.id}:{req['edge']}", group=f"{node.id}/{req['kind']}",
                        subject_id=node.id, text=text, proposed=proposed, confidence=conf)

    def _suggest(self, node: Node, req: dict[str, Any]) -> Node | None:
        """A suggestion only when exactly one eligible connector of the category exists."""
        category = req.get("category")
        if not category:
            return None
        cands = [n for n in self.graph.list_nodes(type=NodeType.CONNECTOR)
                 if n.props.get("category") == category]
        if len(cands) != 1:
            return None
        eid = edge_id(EdgeType(req["edge"]), node.id, cands[0].id)
        if self.store.get_edge(eid, include_tombstoned=True) is not None:  # e.g. user rejected it before
            return None
        return cands[0]

    def _bind_questions(self, vendors: Sequence[Vendor]) -> list[Question]:
        """A connector naming a product but no vendor, when exactly one added vendor is that product. The link
        is only ever made by a person accepting."""
        known = [(v, subtype_names(v.subtype)) for v in vendors if v.subtype]
        if not known:
            return []
        out: list[Question] = []
        for node in self.graph.list_nodes(type=NodeType.CONNECTOR, limit=100_000):
            subtype = str(node.props.get("subtype") or "").lower()
            if not subtype or node.props.get("vendor_id"):
                continue
            matches = [v for v, names in known if subtype in names]
            if len(matches) != 1:
                continue
            vendor = matches[0]
            out.append(Question(
                id=f"bind:{node.id}:{vendor.id}", group=f"{node.id}/vendor", subject_id=node.id,
                text=f"Is connector {_clip(node.name)} your vendor {_clip(vendor.name)}?",
                proposed={"mode": "bind_vendor", "vendor_id": vendor.id}))
        return out

    def _confirm_questions(self) -> list[Question]:
        nodes, edges = low_confidence(self.store, below=self.threshold)
        out: list[Question] = []
        for n in nodes:
            if n.locked:
                continue
            out.append(Question(
                id=f"confirm:{n.id}", group=f"{n.id}/facts", subject_id=n.id,
                text=f"Is {n.type} {_clip(n.name)} correct?",
                proposed={"mode": "confirm", "props": n.props}, confidence=n.confidence))
        for e in edges:
            if e.locked:
                continue
            out.append(Question(
                id=f"confirm:{e.id}", group=f"{self._edge_owner(e)}/{_edge_kind(e)}", subject_id=e.id,
                text=f"Is it right that {e.src} {e.type} {e.dst}?",
                proposed={"mode": "confirm", "props": e.props}, confidence=e.confidence))
        return out

    def _edge_owner(self, e: Edge) -> str:
        for end in (e.src, e.dst):
            if end.startswith("application:"):
                return end
        return e.src

    # ------------------------------------------------------------ reading

    def list_questions(self, *, group: str | None = None, subject_id: str | None = None,
                       status: QuestionStatus | None = None) -> list[Question]:
        """`group` matches exactly or as an application prefix (`application:x` matches `application:x/owners`);
        `subject_id` matches only questions about that exact node or edge."""
        sql, args = "SELECT * FROM questions WHERE true", []
        if subject_id:
            sql += " AND subject_id = %s"
            args.append(subject_id)
        if group:
            sql += " AND (group_key = %s OR group_key LIKE %s)"
            args += [group, group.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"]
        if status:
            sql += " AND status = %s"
            args.append(status.value)
        with psycopg.connect(self.store.database_url, row_factory=dict_row) as conn:
            rows = conn.execute(sql + " ORDER BY group_key, id", args).fetchall()
        return [_to_question(r) for r in rows]

    def add_if_new(self, questions: Sequence[Question]) -> None:
        """Store questions made elsewhere; an id that already exists (open or closed) is left as it is."""
        with psycopg.connect(self.store.database_url) as conn:
            _insert_new(conn, questions)

    def asked_in(self, scope: str) -> list[tuple[Question, Any]]:
        """The `ask:<scope>:<n>` questions, oldest first, each with its answer's value (None without one)."""
        with psycopg.connect(self.store.database_url, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT q.*, a.value AS answer FROM questions q LEFT JOIN answers a ON a.question_id = q.id"
                " WHERE q.id LIKE %s ORDER BY q.created_at", (f"ask:{scope}:%",)).fetchall()
        return [(_to_question(r), r["answer"]) for r in rows]

    def add_question(self, *, scope: str, subject_id: str, group: str, text: str,
                     proposed: dict[str, Any] | None = None) -> Question:
        """Store a question the agent wants a person to answer later. It does not wait for the answer.

        Ids are `ask:<scope>:<n>`; asking the same text again in the same scope returns the existing question.
        """
        with psycopg.connect(self.store.database_url, row_factory=dict_row) as conn:
            same = conn.execute("SELECT * FROM questions WHERE id LIKE %s AND text = %s",
                                (f"ask:{scope}:%", text)).fetchone()
            if same is not None:
                return _to_question(same)
            n = conn.execute("SELECT count(*) AS n FROM questions WHERE id LIKE %s", (f"ask:{scope}:%",)).fetchone()["n"]
            row = conn.execute(
                "INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
                " VALUES (%s, %s, %s, %s, %s, 0) RETURNING *",
                (f"ask:{scope}:{n + 1}", group, subject_id, text, Jsonb(proposed or {}))).fetchone()
        return _to_question(row)

    def get(self, question_id: str) -> Question:
        with psycopg.connect(self.store.database_url, row_factory=dict_row) as conn:
            row = conn.execute("SELECT * FROM questions WHERE id = %s", (question_id,)).fetchone()
        if row is None:
            raise QuestionNotFound(question_id)
        return _to_question(row)

    # ------------------------------------------------------------ answering

    def answer(self, ans: Answer) -> tuple[Question, Node | Edge | None]:
        """Apply the answer through GraphService (user write) and close the question.
        Raises QuestionNotFound, QuestionClosed, ValueError (bad edit value), GraphValidationError."""
        q = self.get(ans.question_id)
        if q.status != QuestionStatus.OPEN:
            raise QuestionClosed(q.id)
        if q.id.startswith("grant:"):
            target, status = self._answer_grant(q, ans)
        elif q.proposed.get("mode") == "missing_edge":
            target, status = self._answer_gap(q, ans)
        elif q.proposed.get("mode") == "bind_vendor":
            target, status = self._answer_bind(q, ans)
        elif q.id.startswith("ask:"):
            target, status = self._answer_ask(q, ans)
        else:
            target = self.graph.apply_user_answer(q.subject_id, ans.action, ans.value,
                                                  user_id=ans.answered_by)
            status = QuestionStatus.ANSWERED
        with psycopg.connect(self.store.database_url) as conn:
            conn.execute("INSERT INTO answers (question_id, action, value, answered_by)"
                         " VALUES (%s,%s,%s,%s)",
                         (q.id, ans.action, Jsonb(ans.value) if ans.value is not None else None,
                          ans.answered_by))
            conn.execute("UPDATE questions SET status = %s WHERE id = %s", (status.value, q.id))
        return self.get(q.id), target

    def _answer_grant(self, q: Question, ans: Answer) -> tuple[Node | None, QuestionStatus]:
        """Privacy opt-in `grant:<source>`: accept records a user grant; reject keeps the source denied."""
        if ans.action == "reject":
            return None, QuestionStatus.DISMISSED
        GraphGrantStore(self.graph).grant(q.subject_id, by=ans.answered_by)
        return self.graph.get_node(GraphGrantStore(self.graph).subject_id), QuestionStatus.ANSWERED

    def _answer_ask(self, q: Question, ans: Answer) -> tuple[Node | Edge | None, QuestionStatus]:
        """A question an agent asked. Text answers are only recorded (the agent reads them later); when the
        question proposed a node or edge ({"node": {...}} or {"edge": {...}}), accept writes it as a user fact
        and an edit with {"node"|"edge": {...}} writes the corrected one."""
        if ans.action == "reject":
            return None, QuestionStatus.DISMISSED
        kind = "edge" if isinstance(q.proposed.get("edge"), dict) else "node" if isinstance(
            q.proposed.get("node"), dict) else None
        if kind is None:
            if ans.action == "edit" and not ans.value:
                raise ValueError("an answer needs value: the text")
            return None, QuestionStatus.ANSWERED
        spec = q.proposed[kind]
        if ans.action == "edit":
            if not isinstance(ans.value, dict) or not isinstance(ans.value.get(kind), dict):
                raise ValueError(f"edit needs value {{'{kind}': {{...}}}}")
            spec = ans.value[kind]
        return self.graph.upsert_user_fact(kind, spec, by=ans.answered_by), QuestionStatus.ANSWERED

    def _answer_bind(self, q: Question, ans: Answer) -> tuple[Node | Edge | None, QuestionStatus]:
        if ans.action == "reject":  # remembered: the dismissed id is never asked again
            return None, QuestionStatus.DISMISSED
        if ans.action != "accept":
            raise ValueError("accept or reject this question")
        node = self.graph.get_node(q.subject_id)
        if node is None:
            raise ValueError(f"{q.subject_id} is no longer in the graph")
        spec = {"id": node.id, "type": node.type, "name": node.name,
                "props": {**node.props, "vendor_id": q.proposed["vendor_id"]}}
        return self.graph.upsert_user_fact("node", spec, by=ans.answered_by), QuestionStatus.ANSWERED

    def _answer_gap(self, q: Question, ans: Answer) -> tuple[Edge | None, QuestionStatus]:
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
        return self.graph.upsert_edge(edge, actor=edge.source), QuestionStatus.ANSWERED


def _insert_new(conn: psycopg.Connection, questions: Iterable[Question]) -> None:
    for q in questions:
        conn.execute(
            "INSERT INTO questions (id, group_key, subject_id, text, proposed, confidence)"
            " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
            (q.id, q.group, q.subject_id, q.text, Jsonb(q.proposed), q.confidence))


def _edge_kind(e: Edge) -> str:
    return {"owned_by": "owners", "contains": "repositories", "deployed_as": "deployments"}.get(
        e.type, "connectors" if e.type in {
            "logs_in", "alerts_to", "tracked_in", "notifies_via", "costs_in"} else "facts")


def _clip(s: str) -> str:
    return s if len(s) <= _MAX_NAME else s[:_MAX_NAME - 1] + "…"


def _to_question(r: dict[str, Any]) -> Question:
    return Question(id=r["id"], group=r["group_key"], subject_id=r["subject_id"], text=r["text"],
                    proposed=r["proposed"], confidence=r["confidence"],
                    status=QuestionStatus(r["status"]), created_at=r["created_at"])
