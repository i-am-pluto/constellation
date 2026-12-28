"""Chat tools that suggest a change. Each one stores a proposal and returns at once; a person decides later."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from constellation.shared.redaction import scrub, scrub_obj
from constellation.graph.links import service as links
from constellation.integrations.directories import service as directories
from constellation.integrations.connectors import catalog
from constellation.graph.model.models import Edge, Node
from constellation.integrations.vendors.service import slug
from constellation.workflows.questions.models import QuestionStatus
from constellation.workflows.tools.catalog import OBJECT, STRING, in_chat, talking
from constellation.workflows.tools.models import ToolCall, ToolDef
from constellation.workflows.tools.exceptions import ToolFailure

PENDING_NOTE = "A person will accept or reject this in the chat. Do not wait for it; finish your reply."


def _check_graph_change(call: ToolCall, kind: str, spec: dict[str, Any]) -> None:
    """Fail now, while the agent can still fix it, rather than when the person accepts."""
    graph = call.services.graph
    try:
        if kind == "node":
            Node(**{"name": spec.get("id", ""), **spec, "source": "user:check", "confidence": 1.0})
        elif kind == "edge":
            Edge(**spec, source="user:check", confidence=1.0)
            missing = [end for end in (spec.get("src"), spec.get("dst")) if graph.get_node(end) is None]
            if missing:
                raise ToolFailure(f"{', '.join(missing)} not in the graph; propose those nodes first")
        else:
            raise ToolFailure("kind must be node or edge")
    except ValidationError as exc:
        raise ToolFailure(f"invalid {kind}: {exc.errors()[0]['msg']}") from None
    type_name = spec.get("type")
    known = graph.type_registry()
    names = set(known.node_types) if kind == "node" else {t.name for t in known.edge_types}
    if type_name not in names:
        raise ToolFailure(f"unknown {kind} type {type_name!r}; known: {', '.join(sorted(names))}")


def propose_graph_change(call: ToolCall) -> Any:
    kind, spec = call.args.get("kind"), scrub_obj(call.args.get("spec") or {})
    if not isinstance(spec, dict):
        raise ToolFailure("spec must be an object")
    spec = {k: v for k, v in spec.items() if k not in ("confidence", "source", "locked", "tombstoned")}
    _check_graph_change(call, kind, spec)
    proposal = call.services.proposals.create(chat_id=call.context.chat_id, kind="graph_change",
                                              payload={"kind": kind, "spec": spec},
                                              reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


def propose_answer(call: ToolCall) -> Any:
    question_id, action = call.args["question_id"], call.args.get("action", "accept")
    if action not in ("accept", "reject", "edit"):
        raise ToolFailure("action must be accept, reject or edit")
    try:
        question = call.services.questions.get(question_id)
    except LookupError:
        raise ToolFailure(f"no question {question_id!r}") from None
    if question.status != QuestionStatus.OPEN:
        raise ToolFailure("that question is already answered")
    value = scrub_obj(call.args.get("value")) if action == "edit" else None
    if action == "edit" and not value:
        raise ToolFailure("an edit needs a value")
    proposal = call.services.proposals.create(
        chat_id=call.context.chat_id, kind="answer",
        payload={"question_id": question_id, "question": question.text, "action": action, "value": value},
        reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


def show_in_graph(call: ToolCall) -> Any:
    """Asks the chat page to focus its graph on these nodes; the page reads the result of this tool call."""
    ids = [str(i) for i in (call.args.get("node_ids") or [])][:50]
    graph = call.services.graph
    found = [i for i in ids if graph.get_node(i) is not None]
    if not found:
        raise ToolFailure("none of those ids are nodes in the graph")
    return {"show": found, "missing": [i for i in ids if i not in found]}


def propose_connection(call: ToolCall) -> Any:
    catalog_id = str(call.args.get("catalog_id") or "")
    try:
        entry = catalog.catalog_entry(catalog_id)
    except KeyError:
        ids = ", ".join(e["id"] for e in catalog.CATALOG)
        raise ToolFailure(f"{catalog_id!r} is not in the catalog; choose one of: {ids}") from None
    if catalog_id == directories.CATALOG_ID:
        raise ToolFailure("a directory needs a name and a location: use propose_directory")
    if any(v.id == slug(entry["name"]) for v in call.services.vendors.list()):
        raise ToolFailure(f"{entry['name']} is already added")
    proposal = call.services.proposals.create(
        chat_id=call.context.chat_id, kind="vendor",
        payload={"catalog_id": catalog_id, "name": entry["name"], "categories": entry["categories"]},
        reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


LINK_FIELDS = ("from_app", "to_app", "kind", "name", "how", "evidence_from", "evidence_to")


def propose_link(call: ToolCall) -> Any:
    spec = scrub_obj({k: call.args[k] for k in LINK_FIELDS if call.args.get(k)})
    graph = call.services.graph
    for field in ("from_app", "to_app"):
        node = graph.get_node(spec.get(field, ""))
        if node is None or node.type != "application" or node.tombstoned:
            raise ToolFailure(f"no application {spec.get(field)!r}; use list_applications")
    if spec["from_app"] == spec["to_app"]:
        raise ToolFailure("an application cannot be linked to itself")
    if spec.get("kind") not in links.KINDS:
        raise ToolFailure(f"kind must be one of {', '.join(links.KINDS)}")
    if not spec.get("name"):
        raise ToolFailure("name is required: the API, queue, topic, event, table or library")
    proposal = call.services.proposals.create(chat_id=call.context.chat_id, kind="link", payload={"spec": spec},
                                              reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


def propose_directory(call: ToolCall) -> Any:
    spec = scrub_obj({k: call.args[k] for k in ("name", "app_ids", "guide") if call.args.get(k) is not None})
    name = spec.get("name") or ""
    if not name:
        raise ToolFailure("name is required")
    try:
        if directories.existing(call.services.vendors, name) is None:
            spec["location"], _ = directories.check_location(str(call.args.get("location") or ""))
    except ValueError as exc:
        raise ToolFailure(str(exc)) from None
    for app_id in spec.get("app_ids") or []:
        if call.services.graph.get_node(app_id) is None:
            raise ToolFailure(f"no application {app_id!r}; use list_applications")
    proposal = call.services.proposals.create(chat_id=call.context.chat_id, kind="directory",
                                              payload={"spec": spec},
                                              reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


TOOLS = [
    ToolDef("propose_directory",
            "Suggest adding a context directory: a repository describing many applications (owners, clusters, how "
            "things are deployed). location is a folder path or a git URL. Leave app_ids out for every application. "
            "Call again with the same name to change its apps or save a guide on how to read it.",
            {"name": STRING, "location": STRING, "app_ids": {"type": "array", "items": STRING}, "guide": STRING,
             "reason": STRING}, ["name", "reason"], False, propose_directory, talking),
    ToolDef("propose_link",
            "Suggest that one application talks to another (the arrow goes from the sender or caller to the "
            "receiver). A person accepts it in the chat. Give evidence as path:line in each app's repository.",
            {"from_app": STRING, "to_app": STRING, "kind": {"type": "string", "enum": list(links.KINDS)},
             "name": STRING, "how": STRING, "evidence_from": {"type": "array", "items": STRING},
             "evidence_to": {"type": "array", "items": STRING}, "reason": STRING},
            ["from_app", "to_app", "kind", "name", "reason"], False, propose_link, in_chat),
    ToolDef("propose_connection",
            "Suggest adding a connection (vendor) from the catalog so agents can reach a tool. A person accepts "
            "it in the chat. Catalog ids: " + ", ".join(f"{e['id']} ({'/'.join(e['categories'])})"
                                                        for e in catalog.CATALOG) + ".",
            {"catalog_id": STRING, "reason": STRING}, ["catalog_id", "reason"], False, propose_connection, talking),
    ToolDef("propose_graph_change",
            "Suggest adding or correcting a node {id, type, name, props} or an edge {type, src, dst, props}. "
            "A person accepts or rejects it in the chat; it returns at once.",
            {"kind": {"type": "string", "enum": ["node", "edge"]}, "spec": OBJECT, "reason": STRING},
            ["kind", "spec", "reason"], False, propose_graph_change, in_chat),
    ToolDef("propose_answer", "Suggest an answer to an open question (accept its proposal, reject it, or edit "
            "with a value). A person confirms it in the chat.",
            {"question_id": STRING, "action": {"type": "string", "enum": ["accept", "reject", "edit"]},
             "value": OBJECT, "reason": STRING}, ["question_id", "action", "reason"], False, propose_answer, in_chat),
    ToolDef("show_in_graph", "Highlight nodes in the graph next to the chat.",
            {"node_ids": {"type": "array", "items": STRING}}, ["node_ids"], True, show_in_graph, talking),
]
