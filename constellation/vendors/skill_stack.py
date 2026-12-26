"""The three layers an agent reads before using an edge, and the assembly of everything a run may use.

An edge from an application to a connector (for example `documented_in` to "notion eng") stacks:
1. the category skill: how docs, comms, logs, ... work in general (constellation/skills/categories);
2. the vendor's own skills, from its plugin, which the harness loads natively (the Skill tool);
3. the edge's connection info: which space, channel, project or index belongs to this application.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from constellation import directories, links
from constellation.tools.catalog import CONSTELLATION_SERVER, CONSTELLATION_SERVER_PREFIX, tools_for
from constellation.tools.run_tokens import RunContext
from constellation.vendors import client as vendor_client
from constellation.vendors.client import LoginExpired
from constellation.vendors.secrets import SecretKeyMissing
from constellation.vendors.library import category_skill
from constellation.vendors.models import Vendor
from constellation.vendors.store import VendorNotFound, VendorStore

FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)
PRIVATE_CATEGORIES = {"comms"}  # people's conversations: a run reads them only after a person grants it
STATUS_HELP = {"needs_login": "someone has to log in to it again on the vendors page",
               "error": "it failed its last check (see the vendors page)",
               "disabled": "it is switched off", "added": "it has not been checked yet"}


class ConnectorRef(BaseModel):
    edge_id: str
    edge_type: str
    category: str
    connector_id: str
    connector_name: str
    vendor_id: str | None = None
    account: str | None = None
    connection_info: str = ""


class RunAssembly(BaseModel):
    """What one harness run gets: servers, plugin folders, tool permissions and a short index for the prompt."""

    mcp_servers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    plugin_dirs: list[Path] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    disallowed_tools: list[str] = Field(default_factory=list)
    prompt_skill_index: str = ""
    needs_grant: list[str] = Field(default_factory=list)  # private vendors left out until someone allows them


def connections_for(graph: Any, application_id: str) -> list[ConnectorRef]:
    """The application's edges that lead to connectors, with the category of each edge type."""
    categories = {t.name: t.category for t in graph.type_registry().edge_types if t.category}
    refs = []
    for edge, other in graph.neighbors(application_id, direction="out"):
        if edge.type in categories and other.type in ("connector", "interface") and not edge.tombstoned:
            refs.append(ConnectorRef(edge_id=edge.id, edge_type=edge.type, category=categories[edge.type],
                                     connector_id=other.id, connector_name=other.name,
                                     vendor_id=other.props.get("vendor_id"), account=other.props.get("account"),
                                     connection_info=edge.connection_info))
    return sorted(refs, key=lambda r: (r.category, r.edge_id))


def server_key(vendor: Vendor, server: str) -> str:
    """The name a vendor server gets in a run; tools then appear as mcp__<key>__<tool>."""
    return vendor.id if server == vendor.id else f"{vendor.id}-{server}"


def _plugin_name(vendor: Vendor) -> str:
    """Claude Code names plugin skills <plugin name>:<skill>; the plugin name is in its manifest."""
    import json

    if vendor.plugin_dir is None:
        return vendor.id
    try:
        return json.loads((Path(vendor.plugin_dir) / ".claude-plugin" / "plugin.json").read_text())["name"]
    except (OSError, ValueError, KeyError):
        return vendor.id


def skill_stack(ref: ConnectorRef, vendor: Vendor | None, graph: Any = None) -> str:
    path = category_skill(ref.category)
    category_text = FRONTMATTER.sub("", path.read_text()) if path.is_file() else f"# {ref.category}\n"
    parts = [f"## 1. Category: {ref.category}\n\n{category_text.strip()}"]
    if ref.category == "interface":
        parts.append(_other_side(ref, graph))
        return "\n\n".join(parts) + "\n"
    if vendor is None:
        parts.append("## 2. Vendor\n\nNo vendor is linked to this connector (props.vendor_id). Ask the person "
                     "which vendor it is, or propose setting it.")
    else:
        lines = [f"## 2. Vendor: {vendor.name} ({vendor.status})"]
        if vendor.status != "ready":
            lines.append(f"Not usable now: {STATUS_HELP.get(vendor.status, vendor.status)}.")
        if vendor.skills:
            plugin = _plugin_name(vendor)
            lines.append("Load the vendor's skills with the Skill tool before calling its tools: "
                         + ", ".join(f"{plugin}:{s.name}" for s in vendor.skills) + ".")
        reads = [f"mcp__{server_key(vendor, t.server)}__{t.name}" for t in vendor.tools if t.access == "read"]
        writes = [f"{t.server}/{t.name}" for t in vendor.tools if t.access == "write"]
        if reads:
            lines.append("Read tools: " + ", ".join(reads) + ".")
        if writes:
            lines.append("Write tools (only through propose_vendor_action, which a person accepts): "
                         + ", ".join(writes) + ".")
        parts.append("\n\n".join(lines))
    info = ref.connection_info.strip() or ("No connection info yet. Look for the space, channel or project "
                                           "yourself, and propose connection info when you find it.")
    account = f" ({ref.account})" if ref.account else ""
    parts.append(f"## 3. Connection info for {ref.edge_type} -> {ref.connector_name}{account}\n\n{info}")
    return "\n\n".join(parts) + "\n"


def _other_side(ref: ConnectorRef, graph: Any) -> str:
    """For a link between applications the second and third layers are the other end and the evidence."""
    app_id = ref.edge_id.split(":", 1)[1].split(">", 1)[0]
    lines = [f"## 2. The link: {app_id} {ref.edge_type} {ref.connector_name}"]
    for p in links.peers(graph, app_id) if graph is not None else []:
        if p["edge_id"] == ref.edge_id:
            lines.append(f"Other side: {p['app_id']}. Its evidence: {', '.join(p['their_evidence']) or 'none yet'}. "
                         f"Our evidence: {', '.join(p['evidence']) or 'none yet'}.")
    lines.append("## 3. What is known about it\n\n" + (ref.connection_info.strip() or "Nothing written yet."))
    return "\n\n".join(lines)


async def run_assembly(graph: Any, vendors: VendorStore, context: RunContext,
                       constellation_server: dict[str, Any] | None = None,
                       granted: Callable[[str], bool] = lambda vendor_id: False) -> RunAssembly:
    """Every usable vendor of the run's application (all ready vendors when the run has none), with logins
    applied to the server configs. Only read tools are allowed; write tools are disallowed outright.
    A vendor in a private category (chat) is used only when `granted(vendor_id)`."""
    assembly = RunAssembly()
    if constellation_server is not None:
        assembly.mcp_servers[CONSTELLATION_SERVER] = constellation_server
    assembly.allowed_tools += [CONSTELLATION_SERVER_PREFIX + t.name for t in tools_for(context)]

    refs = connections_for(graph, context.application_id) if context.application_id else []
    peer_refs: dict[str, list[ConnectorRef]] = {}  # one hop: the connections of the applications it talks to
    for peer in links.neighbour_apps(graph, context.application_id) if context.application_id else []:
        peer_refs[peer] = [r for r in connections_for(graph, peer) if r.category not in ("interface", "directory")]
    if context.application_id:
        wanted: dict[str, Vendor | None] = {}
        for ref in [*refs, *(r for found in peer_refs.values() for r in found)]:
            if ref.vendor_id and ref.vendor_id not in wanted:
                try:
                    wanted[ref.vendor_id] = vendors.get(ref.vendor_id)
                except VendorNotFound:
                    wanted[ref.vendor_id] = None
        candidates = [v for v in wanted.values() if v is not None]
    else:
        candidates = vendors.list()
    shared = directories.visible_to(graph, vendors, context.application_id)
    candidates = [v for v in candidates if directories.CATEGORY not in v.categories] + shared

    unusable: list[str] = []
    for vendor in candidates:
        if vendor.status != "ready":
            unusable.append(f"- {vendor.name} ({vendor.id}) is {vendor.status}: "
                            f"{STATUS_HELP.get(vendor.status, '')}")
            continue
        if PRIVATE_CATEGORIES & set(vendor.categories) and not granted(vendor.id):
            assembly.needs_grant.append(vendor.id)
            unusable.append(f"- {vendor.name} ({vendor.id}) holds private conversations; nobody has allowed "
                            "reading it yet (a person answers the question grant:" + vendor.id + ")")
            continue
        try:
            configs = {server_key(vendor, name): await vendor_client.server_config(vendor.id, name, config,
                                                                                    vendors.database_url)
                       for name, config in vendor.servers.items()}
        except (LoginExpired, SecretKeyMissing, ValueError) as exc:  # ValidationError is a ValueError
            # expired, or the stored login cannot be read (secret key changed or unset, bad refresh reply):
            # either way a person has to log in again, so say so on the vendors page too
            why = "its login expired" if isinstance(exc, LoginExpired) else "its stored login cannot be used"
            vendor_client.mark_needs_login(vendor.id, vendors.database_url, error=why)
            unusable.append(f"- {vendor.name} ({vendor.id}): {why}; someone has to log in again")
            continue
        assembly.mcp_servers.update(configs)
        if vendor.plugin_dir is not None and vendor.skills:  # only skills are loaded from it
            assembly.plugin_dirs.append(Path(vendor.plugin_dir))
        for tool in vendor.tools:
            name = f"mcp__{server_key(vendor, tool.server)}__{tool.name}"
            (assembly.allowed_tools if tool.access == "read" else assembly.disallowed_tools).append(name)

    assembly.prompt_skill_index = _index(context, refs, peer_refs, candidates, unusable)
    if readable := [v for v in shared if v.status == "ready"]:
        assembly.prompt_skill_index += "\n\n" + _directory_index(graph, context.application_id, readable)
    return assembly


def _directory_index(graph: Any, app_id: str | None, shared: list[Vendor]) -> str:
    """The directories a run can read, with how to read each: no link per application is needed."""
    skill = category_skill(directories.CATEGORY).read_text()
    lines = ["Directories (the organisation's record; read only):", FRONTMATTER.sub("", skill).strip()]
    for vendor in shared:
        node = graph.get_node(directories.node_id(vendor.id))
        guide = (node.props.get("guide") if node else "") or "call context_guide"
        edge = graph.get_edge(f"listed_in:{app_id}>{directories.node_id(vendor.id)}") if app_id else None
        listed = f" This application: {edge.connection_info}." if edge and edge.connection_info else ""
        prefix = ", ".join(f"mcp__{server_key(vendor, name)}__context_*" for name in vendor.servers)
        lines.append(f"## {vendor.name} (id {vendor.id}; tools {prefix}){listed}\nGuide: {str(guide)[:2000]}")
    return "\n".join(lines)


def _index(context: RunContext, refs: list[ConnectorRef], peer_refs: dict[str, list[ConnectorRef]],
           vendors: list[Vendor], unusable: list[str]) -> str:
    lines: list[str] = []
    if context.application_id:
        lines.append(f"Connections of {context.application_id}:" if refs else
                     f"{context.application_id} has no connections to vendors yet.")
        names = {v.id: v.name for v in vendors}
        for ref in refs:
            vendor = names.get(ref.vendor_id or "", ref.vendor_id or "no vendor linked")
            lines.append(f"- {ref.edge_type} -> {ref.connector_name} [{vendor}] edge {ref.edge_id}")
        if refs:
            lines.append("Before using a connection, call load_connection(edge_id): it gives the category skill, "
                         "the vendor's skills and this edge's connection info, in that order.")
        for peer, found in peer_refs.items():
            lines.append(f"It talks to {peer}. Its code: read_code/search_code. Its connections (read only):"
                         if found else f"It talks to {peer}. Its code: read_code/search_code.")
            lines += [f"- {r.edge_type} -> {r.connector_name} edge {r.edge_id}" for r in found]
    else:
        ready = [v.name for v in vendors if v.status == "ready"]
        lines.append("Vendors available: " + (", ".join(ready) if ready else "none yet") + ".")
    if unusable:
        lines += ["Vendors you cannot use in this run (tell the person if it matters; they log in on the vendors "
                  "page):", *unusable]
    return "\n".join(lines)
