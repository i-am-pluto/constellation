"""Chat tools for an application's vendor connections: list them, load one edge's four layers, propose writes."""

from __future__ import annotations

from typing import Any

from constellation.integrations.connectors.assembly import connections_for, skill_stack
from constellation.shared.redaction import scrub
from constellation.workflows.tools.catalog import OBJECT, STRING, in_chat
from constellation.workflows.tools.models import ToolCall, ToolDef
from constellation.workflows.tools.exceptions import ToolFailure
from constellation.workflows.tools.proposal_tools import PENDING_NOTE
from constellation.integrations.vendors.exceptions import VendorNotFound


def _vendors(call: ToolCall) -> Any:
    if call.services.vendors is None:
        raise ToolFailure("vendors are not available on this server")
    return call.services.vendors


def _vendor_or_none(call: ToolCall, vendor_id: str | None) -> Any:
    if not vendor_id:
        return None
    try:
        return _vendors(call).get(vendor_id)
    except VendorNotFound:
        return None


def list_connections(call: ToolCall) -> Any:
    app_id = call.args.get("app_id") or call.context.application_id
    if not app_id:
        raise ToolFailure("app_id is required")
    out = []
    for ref in connections_for(call.services.graph, app_id):
        vendor = _vendor_or_none(call, ref.vendor_id)
        out.append({"edge_id": ref.edge_id, "edge_type": ref.edge_type, "category": ref.category,
                    "connector": ref.connector_name, "vendor": vendor.name if vendor else None,
                    "vendor_status": vendor.status if vendor else "no vendor linked",
                    "has_connection_info": bool(ref.connection_info.strip())})
    return out


def load_connection(call: ToolCall) -> Any:
    edge = call.services.graph.get_edge(call.args["edge_id"])
    if edge is None:
        raise ToolFailure(f"no edge {call.args['edge_id']!r}; use list_connections")
    ref = next((r for r in connections_for(call.services.graph, edge.src) if r.edge_id == edge.id), None)
    if ref is None:
        raise ToolFailure("that edge does not lead from an application to a connector or interface")
    return scrub(skill_stack(ref, _vendor_or_none(call, ref.vendor_id), call.services.graph))


def propose_vendor_action(call: ToolCall) -> Any:
    vendor_id, server, tool_name = call.args["vendor_id"], call.args["server"], call.args["tool"]
    try:
        vendor = _vendors(call).get(vendor_id)
    except VendorNotFound:
        raise ToolFailure(f"no vendor {vendor_id!r}") from None
    tool = next((t for t in vendor.tools if t.server == server and t.name == tool_name), None)
    if tool is None:
        raise ToolFailure(f"vendor {vendor_id} has no tool {server}/{tool_name}")
    if tool.access == "read":
        raise ToolFailure("that is a read tool: call it directly instead of proposing it")
    args = call.args.get("args") or {}
    if not isinstance(args, dict):
        raise ToolFailure("args must be an object")
    proposal = call.services.proposals.create(
        chat_id=call.context.chat_id, kind="vendor_write",
        payload={"vendor_id": vendor_id, "vendor": vendor.name, "server": server, "tool": tool_name,
                 "args": args},  # unredacted: the person accepts, and the vendor receives, exactly these
        reason=scrub(str(call.args.get("reason") or "")))
    return {"proposal_id": proposal.id, "status": "pending", "note": PENDING_NOTE}


TOOLS = [
    ToolDef("list_connections", "An application's connections to vendors (docs, comms, logs, ...), with each "
            "vendor's status.", {"app_id": STRING}, [], True, list_connections),
    ToolDef("load_connection", "Everything needed to use one connection: the node skill, the category skill, the "
            "subtype and vendor skills, and the connector with its tools and this edge's connection info. Call it "
            "before using a vendor for an application.",
            {"edge_id": STRING}, ["edge_id"], True, load_connection),
    ToolDef("propose_vendor_action", "Suggest calling one vendor write tool (post a message, create a page or "
            "ticket). A person accepts or rejects it in the chat; it returns at once.",
            {"vendor_id": STRING, "server": STRING, "tool": STRING, "args": OBJECT, "reason": STRING},
            ["vendor_id", "server", "tool", "args", "reason"], False, propose_vendor_action, in_chat),
]
