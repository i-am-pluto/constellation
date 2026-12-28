"""The short index put in a run's prompt: the application's connections, its neighbours and what is unusable."""

from __future__ import annotations

from typing import Any

from constellation.integrations.connectors import catalog
from constellation.integrations.connectors.assembly import server_key
from constellation.integrations.connectors.models import ConnectorRef
from constellation.integrations.directories import service as directories
from constellation.workflows.tools.models import RunContext
from constellation.integrations.vendors.models import Vendor


def skill_index(context: RunContext, refs: list[ConnectorRef], peer_refs: dict[str, list[ConnectorRef]],
                vendors: list[Vendor], unusable: list[str]) -> str:
    if context.application_id:
        lines = _connection_lines(context.application_id, refs, {v.id: v.name for v in vendors})
        lines += _neighbour_lines(peer_refs)
    else:
        ready = [v.name for v in vendors if v.status == "ready"]
        lines = ["Vendors available: " + (", ".join(ready) if ready else "none yet") + "."]
    if unusable:
        lines += ["Vendors you cannot use in this run (tell the person if it matters; they log in on the vendors "
                  "page):", *unusable]
    return "\n".join(lines)


def _connection_lines(app_id: str, refs: list[ConnectorRef], vendor_names: dict[str, str]) -> list[str]:
    lines: list[str] = []
    if node := catalog.node_skill(app_id.partition(":")[0]):
        lines.append(node + "\n")
    lines.append(f"Connections of {app_id}:" if refs else f"{app_id} has no connections to vendors yet.")
    for ref in refs:
        vendor = vendor_names.get(ref.vendor_id or "", ref.vendor_id or "no vendor linked")
        lines.append(f"- {ref.edge_type} -> {ref.connector_name} [{vendor}] edge {ref.edge_id}")
    if refs:
        lines.append("Before using a connection, call load_connection(edge_id): it gives the node skill, the "
                     "category skill, the subtype and vendor skills, and the connector with this edge's "
                     "connection info, in that order.")
    return lines


def _neighbour_lines(peer_refs: dict[str, list[ConnectorRef]]) -> list[str]:
    lines: list[str] = []
    for peer, found in peer_refs.items():
        lines.append(f"It talks to {peer}. Its code: read_code/search_code. Its connections (read only):"
                     if found else f"It talks to {peer}. Its code: read_code/search_code.")
        lines += [f"- {r.edge_type} -> {r.connector_name} edge {r.edge_id}" for r in found]
    return lines


def directory_index(graph: Any, app_id: str | None, shared: list[Vendor]) -> str:
    """The directories a run can read, with how to read each: no link per application is needed."""
    lines = ["Directories (the organisation's record; read only):",
             catalog.category_skill(directories.CATEGORY) or ""]
    for vendor in shared:
        node = graph.get_node(directories.node_id(vendor.id))
        guide = (node.props.get("guide") if node else "") or "call context_guide"
        edge = graph.get_edge(f"listed_in:{app_id}>{directories.node_id(vendor.id)}") if app_id else None
        listed = f" This application: {edge.connection_info}." if edge and edge.connection_info else ""
        servers = ", ".join(server_key(vendor, name) for name in vendor.servers)
        lines.append(f"## {vendor.name} (id {vendor.id}; its context_* tools are on server {servers}){listed}\n"
                     f"Guide: {str(guide)[:2000]}")
    return "\n".join(lines)
