"""Tools that read the graph, plus the two writes onboarding may make: model facts and questions."""

from __future__ import annotations

import re
from typing import Any

from constellation.shared.redaction import scrub, scrub_obj
from constellation.integrations.connectors import catalog
from constellation.graph.model.models import SOURCE_RE, Edge, Node, NodeType
from constellation.graph.model.queries import low_confidence
from constellation.workflows.questions.models import QuestionStatus
from constellation.workflows.tools.catalog import NUMBER, OBJECT, STRING, may_write_model_facts
from constellation.workflows.tools.models import ToolCall, ToolDef
from constellation.workflows.tools.exceptions import ToolFailure

MAX_LIST = 100
MAX_SEARCH = 25
# Model facts stay below what deterministic scanners report, so a scanner can always correct a model.
MODEL_MAX_CONFIDENCE = 0.85
MODEL_DEFAULT_CONFIDENCE = 0.6
UNSAFE_IN_SOURCE = re.compile(r"[^A-Za-z0-9_.:/-]+")


def brief(item: Node | Edge) -> dict[str, Any]:
    """The short form of a node or edge that most tools return."""
    return {"id": item.id, "type": item.type, "name": getattr(item, "name", None) or item.id,
            "confidence": item.confidence, "locked": item.locked, "source": item.source}


def source_kind(source: str) -> str:
    head = (source or "").partition(":")[0]
    return head if head in ("user", "model") else "scanner"


def application_scope(graph: Any, app_id: str) -> set[str]:
    """Ids of everything within three hops of an application: what counts as "about" that application."""
    sub = graph.subgraph(app_id, depth=3)
    return {n.id for n in sub.nodes} | {e.id for e in sub.edges}


# ------------------------------------------------------------------ reads

def list_applications(call: ToolCall) -> Any:
    apps = call.services.graph.list_nodes(type=NodeType.APPLICATION, limit=MAX_LIST)
    return [{"id": n.id, "name": n.name, "confidence": n.confidence} for n in apps]


def get_application(call: ToolCall) -> Any:
    graph = call.services.graph
    node = graph.get_node(call.args["app_id"])
    if node is None or node.type != NodeType.APPLICATION:
        raise ToolFailure(f"no application {call.args['app_id']!r}; use search_graph to find its id")
    neighbours = graph.neighbors(node.id)
    counts: dict[str, int] = {}
    for _edge, other in neighbours:
        counts[other.type] = counts.get(other.type, 0) + 1
    return {"node": brief(node) | {"props": node.props}, "counts": counts,
            "neighbours": [{"edge": e.type, "edge_id": e.id, "direction": "out" if e.src == node.id else "in",
                            "id": other.id, "type": other.type, "name": other.name, "confidence": e.confidence}
                           for e, other in neighbours[:MAX_LIST]],
            "skill": catalog.node_skill(node.type)}


def search_graph(call: ToolCall) -> Any:
    query = (call.args.get("query") or "").strip()
    if not query:
        raise ToolFailure("query is required")
    return [brief(n) for n in call.services.graph.search(query, type=call.args.get("type"), limit=MAX_SEARCH)]


def get_neighbourhood(call: ToolCall) -> Any:
    graph = call.services.graph
    root = call.args["node_id"]
    if graph.get_node(root) is None:
        raise ToolFailure(f"no node {root!r}")
    sub = graph.subgraph(root, depth=max(1, min(int(call.args.get("depth", 1)), 3)))
    return {"nodes": [brief(n) for n in sub.nodes[:MAX_LIST]],
            "edges": [{"id": e.id, "type": e.type, "src": e.src, "dst": e.dst, "confidence": e.confidence,
                       "has_connection_info": bool(e.connection_info)} for e in sub.edges[:MAX_LIST]]}


def explain(call: ToolCall) -> Any:
    graph = call.services.graph
    target = call.args["id"]
    item = graph.get_node(target) or graph.get_edge(target)
    if item is None:
        raise ToolFailure(f"nothing in the graph with id {target!r}")
    history = graph.events(target_id=target, limit=50)
    out = {"item": brief(item) | {"props": item.props, "kind": "node" if isinstance(item, Node) else "edge"},
           "source_kind": source_kind(item.source),
           "history": [{"at": e.at.isoformat(), "actor": e.actor, "source_kind": source_kind(e.actor),
                        "action": e.action} for e in history]}
    if isinstance(item, Node) and (skill := catalog.node_skill(item.type)):
        out["skill"] = skill
    return out


def _open_questions(call: ToolCall, app_id: str | None) -> list[Any]:
    questions = call.services.questions.list_questions(status=QuestionStatus.OPEN)
    if app_id:
        scope = application_scope(call.services.graph, app_id)
        questions = [q for q in questions if q.subject_id in scope or q.group.startswith(app_id)]
    return questions


def list_questions(call: ToolCall) -> Any:
    return [{"id": q.id, "subject_id": q.subject_id, "text": q.text, "proposed": q.proposed}
            for q in _open_questions(call, call.args.get("app_id"))[:MAX_LIST]]


def list_gaps(call: ToolCall) -> Any:
    """Low-confidence facts and open questions: the places where the graph is unsure or incomplete."""
    app_id = call.args.get("app_id")
    graph, threshold = call.services.graph, call.services.questions.threshold
    scope = application_scope(graph, app_id) if app_id else None
    nodes, edges = low_confidence(graph.store, below=threshold)
    gaps: list[dict[str, Any]] = []
    for kind, items in (("node", nodes), ("edge", edges)):
        for item in items:
            if item.locked or (scope is not None and item.id not in scope):
                continue
            gaps.append({"id": item.id, "kind": kind, "name": getattr(item, "name", None) or item.id,
                         "why": f"confidence {item.confidence:.2f} is below {threshold:g}"})
    gaps += [{"id": q.id, "kind": "question", "name": q.text, "why": "open question"}
             for q in _open_questions(call, app_id)]
    return gaps[:MAX_LIST]


# ------------------------------------------------------------------ onboarding writes

def model_source(context_model_id: str, how: str) -> str:
    """`model:<id>:<how>`, where `how` says how the agent got the fact (read/<file>, infer, ...)."""
    clean = UNSAFE_IN_SOURCE.sub("-", (how or "").strip()).strip("-:/")[:80]
    if not clean:
        raise ToolFailure("`how` is required: say how you got this fact, e.g. read/README.md or infer")
    source = f"model:{context_model_id}:{clean}"
    if not SOURCE_RE.match(source):
        raise ToolFailure(f"invalid `how` {how!r}")
    return source


def record_model_fact(call: ToolCall) -> Any:
    kind, spec = call.args.get("kind"), scrub_obj(call.args.get("spec") or {})
    if kind not in ("node", "edge") or not isinstance(spec, dict):
        raise ToolFailure("kind must be node or edge, and spec an object")
    source = model_source(call.context.model_id, call.args.get("how", ""))
    requested = float(call.args.get("confidence", MODEL_DEFAULT_CONFIDENCE))
    meta = {"confidence": max(0.0, min(requested, MODEL_MAX_CONFIDENCE)), "source": source}
    spec = {k: v for k, v in spec.items() if k not in ("confidence", "source", "locked", "tombstoned")}
    graph = call.services.graph
    try:
        if kind == "node":
            written = graph.upsert_node(Node(**{"name": spec.get("id", ""), **spec, **meta}), actor=source)
        else:
            written = graph.upsert_edge(Edge(**spec, **meta), actor=source)
    except ValueError as exc:  # includes pydantic validation and GraphValidationError
        raise ToolFailure(str(exc)) from None
    return brief(written)


def create_question(call: ToolCall) -> Any:
    text = scrub(str(call.args.get("text") or "")).strip()
    if not text:
        raise ToolFailure("text is required: one short, specific question")
    context = call.context
    subject = call.args.get("subject_id") or context.application_id or "graph"
    question = call.services.questions.add_question(
        scope=context.job_id or context.chat_id or context.run_id, subject_id=subject,
        group=f"{context.application_id or subject}/questions", text=text,
        proposed=scrub_obj(call.args.get("proposed") or {}))
    return {"question_id": question.id, "status": "open",
            "note": "The person will answer later; carry on with what you can do now."}


TOOLS = [
    ToolDef("list_applications", "List the applications in the graph (id, name, confidence).", {}, [], True,
            list_applications),
    ToolDef("get_application", "One application with its neighbours and counts by type.", {"app_id": STRING},
            ["app_id"], True, get_application),
    ToolDef("search_graph", "Find nodes whose name or id contains the query (at most 25), best matches first.",
            {"query": STRING, "type": STRING}, ["query"], True, search_graph),
    ToolDef("get_neighbourhood", "Nodes and edges around a node, up to 3 hops.",
            {"node_id": STRING, "depth": NUMBER}, ["node_id"], True, get_neighbourhood),
    ToolDef("explain", "A node or edge with its confidence, where it came from (user, scanner, model) and its "
            "history.", {"id": STRING}, ["id"], True, explain),
    ToolDef("list_gaps", "Low-confidence facts and open questions, optionally for one application.",
            {"app_id": STRING}, [], True, list_gaps),
    ToolDef("list_questions", "Open questions, optionally for one application.", {"app_id": STRING}, [], True,
            list_questions),
    ToolDef("record_model_fact",
            "Record a fact you found as a model fact (confidence at most 0.85; a person or scanner can override). "
            "spec is a node {id, type, name, props} or an edge {type, src, dst, props}. `how` says how you got "
            "it: read/<file>, infer, ...",
            {"kind": {"type": "string", "enum": ["node", "edge"]}, "spec": OBJECT, "how": STRING,
             "confidence": NUMBER}, ["kind", "spec", "how"], False, record_model_fact, may_write_model_facts),
    ToolDef("create_question",
            "Ask the person one short question for later, when a fact cannot be found in the code. Does not wait "
            "for the answer.", {"text": STRING, "subject_id": STRING, "proposed": OBJECT}, ["text"], False,
            create_question),
]
