"""The four layers an agent reads before using an edge.

An edge from an application to a connector (for example `documented_in` to "notion eng") stacks:
1. the node skill: what the node the edge starts at is (connectors/nodes/<type>);
2. the category skill: how docs, comms, logs, ... work in general (connectors/<category>);
3. the subtype skill (connectors/<category>/<subtype>) and the vendor's own plugin skills, which the harness
   loads natively (the Skill tool);
4. the actual connector: the vendor, its tools and the edge's connection info (which space, channel, project or
   index belongs to this application).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from constellation import links
from constellation.connectors import catalog
from constellation.vendors.models import Vendor

STATUS_HELP = {"needs_login": "someone has to log in to it again on the vendors page",
               "error": "it failed its last check (see the vendors page)",
               "disabled": "it is switched off", "added": "it has not been checked yet"}


class ConnectorRef(BaseModel):
    edge_id: str
    edge_type: str
    source_type: str  # the node type the edge starts at
    category: str
    connector_id: str
    connector_name: str
    vendor_id: str | None = None
    account: str | None = None
    connection_info: str = ""


def connections_for(graph: Any, application_id: str) -> list[ConnectorRef]:
    """The node's edges that lead to connectors, with the category of each edge type."""
    categories = {t.name: t.category for t in graph.type_registry().edge_types if t.category}
    source_type = application_id.partition(":")[0]
    refs = []
    for edge, other in graph.neighbors(application_id, direction="out"):
        if edge.type in categories and other.type in ("connector", "interface") and not edge.tombstoned:
            refs.append(ConnectorRef(edge_id=edge.id, edge_type=edge.type, source_type=source_type,
                                     category=categories[edge.type], connector_id=other.id,
                                     connector_name=other.name, vendor_id=other.props.get("vendor_id"),
                                     account=other.props.get("account"), connection_info=edge.connection_info))
    return sorted(refs, key=lambda r: (r.category, r.edge_id))


def server_key(vendor: Vendor, server: str) -> str:
    """The name a vendor server gets in a run; tools then appear as mcp__<key>__<tool>."""
    return vendor.id if server == vendor.id else f"{vendor.id}-{server}"


def _plugin_name(vendor: Vendor) -> str:
    """Claude Code names plugin skills <plugin name>:<skill>; the plugin name is in its manifest."""
    if vendor.plugin_dir is None:
        return vendor.id
    try:
        return json.loads((Path(vendor.plugin_dir) / ".claude-plugin" / "plugin.json").read_text())["name"]
    except (OSError, ValueError, KeyError):
        return vendor.id


def skill_stack(ref: ConnectorRef, vendor: Vendor | None, graph: Any = None) -> str:
    parts = []
    if node := catalog.node_skill(ref.source_type):
        parts.append(f"## 1. Node: {ref.source_type}\n\n{node}")
    category = catalog.category_skill(ref.category) or f"# {ref.category}"
    parts.append(f"## 2. Category: {ref.category}\n\n{category}")
    if ref.category == "interface":
        parts.append(_other_side(ref, graph))
    else:
        parts += [_subtype_layer(vendor), _connector_layer(ref, vendor)]
    return "\n\n".join(parts) + "\n"


def _subtype_layer(vendor: Vendor | None) -> str:
    if vendor is None:
        return "## 3. Subtype: unknown\n\nNo vendor is linked, so there is no subtype skill."
    lines = [f"## 3. Subtype: {vendor.subtype or 'none'}"]
    if vendor.subtype and (text := catalog.subtype_skill(vendor.subtype)):
        lines.append(text)
    if vendor.skills:
        plugin = _plugin_name(vendor)
        lines.append("Load the vendor's skills with the Skill tool before calling its tools: "
                     + ", ".join(f"{plugin}:{s.name}" for s in vendor.skills) + ".")
    if len(lines) == 1:
        lines.append("No subtype or plugin skill: go by the tool descriptions.")
    return "\n\n".join(lines)


def _connector_layer(ref: ConnectorRef, vendor: Vendor | None) -> str:
    lines = [f"## 4. Connector: {ref.connector_name}"]
    if vendor is None:
        lines.append("No vendor is linked to this connector (props.vendor_id). Ask the person which vendor it is, "
                     "or propose setting it.")
    else:
        lines.append(f"Vendor: {vendor.name} ({vendor.status}).")
        if vendor.status != "ready":
            lines.append(f"Not usable now: {STATUS_HELP.get(vendor.status, vendor.status)}.")
        if vendor.categories and ref.category not in vendor.categories:
            lines.append(f"Warning: {vendor.name} is set up for {', '.join(vendor.categories)}, not "
                         f"{ref.category}. Check it is the right connector before relying on it.")
        reads = [f"mcp__{server_key(vendor, t.server)}__{t.name}" for t in vendor.tools if t.access == "read"]
        writes = [f"{t.server}/{t.name}" for t in vendor.tools if t.access == "write"]
        if reads:
            lines.append("Read tools: " + ", ".join(reads) + ".")
        if writes:
            lines.append("Write tools (only through propose_vendor_action, which a person accepts): "
                         + ", ".join(writes) + ".")
    info = ref.connection_info.strip() or ("No connection info yet. Look for the space, channel or project "
                                           "yourself, and propose connection info when you find it.")
    account = f" ({ref.account})" if ref.account else ""
    lines.append(f"### Connection info for {ref.edge_type} -> {ref.connector_name}{account}\n\n{info}")
    return "\n\n".join(lines)


def _other_side(ref: ConnectorRef, graph: Any) -> str:
    """For a link between applications the third and fourth layers are the other end and the evidence."""
    app_id = ref.edge_id.split(":", 1)[1].split(">", 1)[0]
    lines = [f"## 3. The link: {app_id} {ref.edge_type} {ref.connector_name}"]
    for p in links.peers(graph, app_id) if graph is not None else []:
        if p["edge_id"] == ref.edge_id:
            lines.append(f"Other side: {p['app_id']}. Its evidence: {', '.join(p['their_evidence']) or 'none yet'}. "
                         f"Our evidence: {', '.join(p['evidence']) or 'none yet'}.")
    lines.append("## 4. What is known about it\n\n" + (ref.connection_info.strip() or "Nothing written yet."))
    return "\n\n".join(lines)
