"""Chat tools (T121): read the graph, find gaps, scan, and propose changes as cards.

Built on `onboarding_registry` (graph_*, scanners, connectors, ask_user). Nothing here deletes or writes the
graph directly: a change is a `confirm_fact` card that is applied as a locked user fact only after Accept.
Every output goes through `scrub_obj`; private sources hit the PrivacyGate.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from constellation.connectors.scrub import scrub, scrub_obj
from constellation.graph.models import EdgeType, NodeType
from constellation.graph.queries import low_confidence
from constellation.harness.base import ToolSpec
from constellation.harness.chat import apply
from constellation.harness.onboarding.ask import AskUser
from constellation.harness.onboarding.tools import OnboardingTools, onboarding_registry
from constellation.harness.privacy import PrivacyGate
from constellation.harness.tools import ToolRegistry, _schema, to_jsonable
from constellation.questions.models import Answer, QuestionStatus
from constellation.questions.service import QuestionClosed, QuestionNotFound, QuestionService

MAX_SEARCH = 25
MAX_LIST = 100
_S, _O = {"type": "string"}, {"type": "object"}
_ACTIONS = {"type": "string", "enum": ["accept", "reject", "edit"]}


def _source_kind(source: str) -> str:
    head = (source or "").partition(":")[0]
    return head if head in ("user", "model") else "scanner"


def _brief(item: Any) -> dict[str, Any]:
    return {"id": item.id, "type": item.type.value, "name": getattr(item, "name", None) or item.id,
            "confidence": item.confidence, "locked": item.locked, "source": item.source}


def _app_scope(graph: Any, app_id: str) -> set[str]:
    sub = graph.subgraph(app_id, depth=3)
    return {n.id for n in sub.nodes} | {e.id for e in sub.edges}


class ChatTools:
    def __init__(self, graph: Any, session: Any, scan_starter: Callable[[str, str], str] | None,
                 base: OnboardingTools, **_: Any) -> None:
        self.graph = graph
        self.session = session
        self.scan_starter = scan_starter or getattr(session, "scan_starter", None)
        self.base = base
        self.questions: QuestionService = getattr(session, "questions", None) or QuestionService(graph)

    # -- reads --------------------------------------------------------------------------------
    def list_applications(self, a: dict[str, Any]) -> Any:
        apps = self.graph.list_nodes(type=NodeType.APPLICATION, limit=MAX_LIST)
        return [{"id": n.id, "name": n.name, "confidence": n.confidence} for n in apps]

    def get_application(self, a: dict[str, Any]) -> Any:
        node = self.graph.get_node(a["app_id"])
        if node is None or node.type != NodeType.APPLICATION:
            raise ValueError(f"no application {a['app_id']!r}")
        near = self.graph.neighbors(node.id)
        counts: dict[str, int] = {}
        for _e, n in near:
            counts[n.type.value] = counts.get(n.type.value, 0) + 1
        return {"node": _brief(node) | {"props": node.props}, "counts": counts,
                "neighbours": [{"edge": e.type.value, "edge_id": e.id, "direction": "out" if e.src == node.id else "in",
                                "id": n.id, "type": n.type.value, "name": n.name, "confidence": e.confidence}
                               for e, n in near[:MAX_LIST]]}

    def list_gaps(self, a: dict[str, Any]) -> Any:
        app_id = a.get("app_id")
        scope = _app_scope(self.graph, app_id) if app_id else None
        nodes, edges = low_confidence(self.graph.store, below=self.questions.threshold)
        out: list[dict[str, Any]] = []
        for kind, items in (("node", nodes), ("edge", edges)):
            for it in items:
                if it.locked or (scope is not None and it.id not in scope):
                    continue
                out.append({"id": it.id, "kind": kind, "name": getattr(it, "name", None) or it.id,
                            "confidence": it.confidence,
                            "why": f"confidence {it.confidence:.2f} is below {self.questions.threshold:g}"})
        for q in self._open_questions(app_id):
            out.append({"id": q.id, "kind": "question", "name": q.text, "confidence": q.confidence,
                        "why": "open question"})
        return out[:MAX_LIST]

    def _open_questions(self, app_id: str | None) -> list[Any]:
        qs = self.questions.list_questions(group=app_id or None, status=QuestionStatus.OPEN)
        qs = [q for q in qs if not q.id.startswith("ask:")]
        if app_id:
            scope = _app_scope(self.graph, app_id)
            qs = [q for q in qs if q.subject_id in scope or q.group.startswith(app_id)]
        return qs

    def list_questions(self, a: dict[str, Any]) -> Any:
        return [{"id": q.id, "subject_id": q.subject_id, "text": q.text, "proposed": q.proposed,
                 "confidence": q.confidence} for q in self._open_questions(a.get("app_id"))[:MAX_LIST]]

    def explain(self, a: dict[str, Any]) -> Any:
        tid = a["id"]
        item = self.graph.get_node(tid) or self.graph.get_edge(tid)
        if item is None:
            raise ValueError(f"nothing in the graph with id {tid!r}")
        events = self.graph.events(target_id=tid, limit=50)
        return {"item": _brief(item) | {"props": item.props, "kind": "node" if hasattr(item, "name") else "edge"},
                "source_kind": _source_kind(item.source),
                "sources": sorted({_source_kind(item.source), *(_source_kind(e.actor) for e in events)}),
                "history": [{"at": e.at.isoformat(), "actor": e.actor, "source_kind": _source_kind(e.actor),
                             "action": e.action} for e in events]}

    def search_graph(self, a: dict[str, Any]) -> Any:
        q = (a.get("query") or "").strip().lower()
        if not q:
            raise ValueError("query is required")
        t = NodeType(a["type"]) if a.get("type") else None
        hits = [n for n in self.graph.list_nodes(type=t, limit=5000) if q in n.id.lower() or q in n.name.lower()]
        return [_brief(n) for n in hits[:MAX_SEARCH]]

    # -- actions ------------------------------------------------------------------------------
    def start_scan(self, a: dict[str, Any]) -> Any:
        path, name = a.get("path"), a.get("name")
        if not path:
            app_id = a.get("app_id")
            app = self.graph.get_node(app_id) if app_id else None
            if app is None:
                raise ValueError("give a path under the repositories root, or an application id that has a repository")
            for e in self.graph.list_edges(type=EdgeType.CONTAINS, dst=app.id):
                repo = self.graph.get_node(e.src)
                if repo is not None and repo.props.get("path"):
                    path = repo.props["path"]
                    break
            if not path:
                raise ValueError(f"application {app.id!r} has no repository with a local path")
            name = name or app.name
        if self.scan_starter is None:
            raise RuntimeError("scanning is not available in this chat")
        from fastapi import HTTPException

        from constellation.api.routers.sessions import resolve_repo_path

        try:
            real = resolve_repo_path(path)
        except HTTPException as exc:
            raise ValueError((exc.detail or {}).get("message", "path not allowed")) from None
        job_id = self.scan_starter(real, name or os.path.basename(real.rstrip("/")))
        return {"job_id": job_id, "link": f"/jobs/{job_id}"}

    def query_connector(self, a: dict[str, Any]) -> Any:
        return self.base.call_connector(a)

    def show_in_graph(self, a: dict[str, Any]) -> Any:
        nid = a["node_id"]
        if self.graph.get_node(nid) is None:
            raise ValueError(f"no node {nid!r}")
        if self.session is None:
            return {"focus": nid, "shown": False}
        self.session.events.append(self.session.job_id, "message", {"role": "agent", "text": "", "focus": nid})
        return {"focus": nid, "shown": True}

    # -- proposals (cards) --------------------------------------------------------------------
    def _ask(self) -> AskUser:
        if self.session is None:
            raise RuntimeError("proposals need a chat session")
        s = self.session
        return AskUser(s.broker, s.events, s.jobs, s.questions, self.base.gate, s.job_id)

    def _answered_by(self, ask: AskUser, qid: str) -> str:
        with ask._conn() as c:
            row = c.execute("SELECT answered_by FROM answers WHERE question_id = %s ORDER BY answered_at DESC LIMIT 1",
                            (qid,)).fetchone()
        return (row or {}).get("answered_by") or "local"

    async def propose_change(self, a: dict[str, Any]) -> Any:
        kind, spec = a.get("kind"), scrub_obj(a.get("spec") or {})
        if kind not in ("node", "edge") or not isinstance(spec, dict):
            raise ValueError("kind must be node or edge and spec an object")
        spec = {k: v for k, v in spec.items() if k not in ("confidence", "source", "locked")}
        apply.build(kind, spec)  # raises when the spec is not a valid node or edge
        if kind == "edge":
            for end in (spec["src"], spec["dst"]):
                if self.graph.get_node(end) is None:
                    raise ValueError(f"edge end {end!r} is not in the graph")
        ask = self._ask()
        reason = scrub(str(a.get("reason") or "")).strip()
        what = apply.fact_id(kind, spec)
        out = await ask({"kind": "confirm_fact", "text": f"Apply this change to {what}? {reason}".strip(),
                         "proposed": {kind: spec}})
        ans = out["answer"]
        applied = False
        if ans["action"] in ("accept", "edit"):
            applied = apply.ensure_applied(self.graph, kind, spec, action=ans["action"], value=ans["value"],
                                           by=self._answered_by(ask, out["question_id"]))
        return {"question_id": out["question_id"], "answer": ans["action"], "applied": ans["action"] != "reject",
                "wrote_here": applied}

    async def propose_answer(self, a: dict[str, Any]) -> Any:
        qid, action, value = a["question_id"], a["action"], a.get("value")
        if action not in ("accept", "reject", "edit"):
            raise ValueError("action must be accept, reject or edit")
        try:
            q = self.questions.get(qid)
        except QuestionNotFound:
            raise ValueError(f"no question {qid!r}") from None
        if q.status != QuestionStatus.OPEN:
            raise ValueError(f"question {qid!r} is already closed")
        ask = self._ask()
        out = await ask({"kind": "confirm_fact", "text": scrub(f"Answer '{action}' to: {q.text}"),
                         "proposed": {"question_id": qid, "action": action, "value": scrub_obj(value)}})
        ans = out["answer"]
        if ans["action"] == "reject":
            return {"question_id": out["question_id"], "applied": False}
        final_action = action if ans["action"] == "accept" else "edit"
        final_value = value if ans["action"] == "accept" else ans["value"]
        by = self._answered_by(ask, out["question_id"])
        try:
            self.questions.answer(Answer(question_id=qid, action=final_action,
                                         value=final_value if isinstance(final_value, dict) else None, answered_by=by))
        except QuestionClosed:
            pass
        return {"question_id": out["question_id"], "applied": True}


def _wrap(fn: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
    return lambda a: scrub_obj(to_jsonable(fn(a)))


def _awrap(fn: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], Any]:
    async def run(a: dict[str, Any]) -> Any:
        return scrub_obj(to_jsonable(await fn(a)))

    return run


def chat_registry(graph: Any, session: Any = None, **kw: Any) -> ToolRegistry:
    """Onboarding tools plus the chat tools. `scan_starter(path, name) -> job_id` may be given as a keyword or as
    an attribute of `session`; `session` is a SessionContext (broker, events, jobs, questions, job_id)."""
    scan_starter = kw.pop("scan_starter", None)
    kw.setdefault("gate", PrivacyGate())
    r = onboarding_registry(graph, session, **kw)
    base = OnboardingTools(graph, **kw)
    t = ChatTools(graph, session, scan_starter, base)
    add = lambda n, d, props, req, fn: r.register(  # noqa: E731
        ToolSpec(name=n, description=d, input_schema=_schema(props, req)), _wrap(fn))
    add("list_applications", "List the applications in the graph (id, name, confidence).", {}, [], t.list_applications)
    add("get_application", "One application with its neighbours and counts by type.", {"app_id": _S}, ["app_id"],
        t.get_application)
    add("list_gaps", "Low-confidence facts and open questions, optionally for one application.", {"app_id": _S}, [],
        t.list_gaps)
    add("explain", "Show a node or edge with confidence, where it came from (user, scanner, model) and its history.",
        {"id": _S}, ["id"], t.explain)
    add("search_graph", "Find nodes whose id or name contains the query (at most 25).",
        {"query": _S, "type": _S}, ["query"], t.search_graph)
    add("start_scan", "Scan a repository under the repositories root, by path or by application id. Returns the job id; "
                      "progress is at /jobs/<id>.", {"app_id": _S, "path": _S, "name": _S}, [], t.start_scan)
    add("list_questions", "Open questions, optionally for one application.", {"app_id": _S}, [], t.list_questions)
    add("query_connector", "Read from a connector attached to an application. Private sources need the person's opt-in.",
        {"app_id": _S, "connector_id": _S, "method": _S, "args": _O}, ["app_id", "connector_id", "method"],
        t.query_connector)
    add("show_in_graph", "Focus a node in the graph pane beside the chat.", {"node_id": _S}, ["node_id"],
        t.show_in_graph)
    r.register_async(ToolSpec(
        name="propose_change",
        description="Propose a graph change as a card. Nothing is written until the person accepts. "
                    "spec is a node {id,type,name,props} or an edge {type,src,dst,props}; reason is one short sentence.",
        input_schema=_schema({"kind": {"type": "string", "enum": ["node", "edge"]}, "spec": _O, "reason": _S},
                             ["kind", "spec", "reason"])), _awrap(t.propose_change))
    r.register_async(ToolSpec(
        name="propose_answer",
        description="Propose an answer to an open question as a card; it is applied only when the person accepts.",
        input_schema=_schema({"question_id": _S, "action": _ACTIONS, "value": _O}, ["question_id", "action"])),
        _awrap(t.propose_answer))
    return r
