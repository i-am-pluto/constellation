"""Everything one harness run may use: MCP servers, skill folders, tool permissions and a short prompt index."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from constellation.graph.links import service as links
from constellation.integrations.directories import service as directories
from constellation.integrations.connectors.assembly import STATUS_HELP, connections_for, server_key
from constellation.integrations.connectors.models import ConnectorRef
from constellation.workflows.tools.catalog import CONSTELLATION_SERVER, tools_for
from constellation.agent.harness.models import ToolRef
from constellation.workflows.tools.models import RunAssembly, RunContext
from constellation.workflows.tools.prompt_index import directory_index, skill_index
from constellation.integrations.vendors import client as vendor_client
from constellation.integrations.vendors.exceptions import LoginExpired, SecretKeyMissing, VendorNotFound
from constellation.integrations.vendors.models import Vendor
from constellation.integrations.vendors.store import VendorStore

PRIVATE_CATEGORIES = {"comms"}  # people's conversations: a run reads them only after a person grants it


async def run_assembly(graph: Any, vendors: VendorStore, context: RunContext,
                       constellation_server: dict[str, Any] | None = None,
                       granted: Callable[[str], bool] = lambda vendor_id: False) -> RunAssembly:
    """Every usable vendor of the run's application (all ready vendors when the run has none), with logins
    applied to the server configs. Only read tools are allowed; write tools are blocked outright.
    A vendor in a private category (chat) is used only when `granted(vendor_id)`."""
    assembly = _constellation_only(context, constellation_server)
    app_id = context.application_id
    refs = connections_for(graph, app_id) if app_id else []
    peer_refs = _neighbour_connections(graph, app_id) if app_id else {}
    connected = _connected_vendors(vendors, refs, peer_refs) if app_id else vendors.list()
    shared = directories.visible_to(graph, vendors, app_id)
    candidates = [v for v in connected if directories.CATEGORY not in v.categories] + shared

    unusable: list[str] = []
    for vendor in candidates:
        if (reason := await _add_vendor(assembly, vendors.database_url, vendor, granted)) is not None:
            unusable.append(reason)

    assembly.prompt_skill_index = skill_index(context, refs, peer_refs, candidates, unusable)
    if readable := [v for v in shared if v.status == "ready"]:
        assembly.prompt_skill_index += "\n\n" + directory_index(graph, app_id, readable)
    return assembly


def _constellation_only(context: RunContext, constellation_server: dict[str, Any] | None) -> RunAssembly:
    """The start of every assembly: Constellation's own server and the tools this run may call on it."""
    assembly = RunAssembly()
    if constellation_server is not None:
        assembly.mcp_servers[CONSTELLATION_SERVER] = constellation_server
    assembly.allowed_tools += [ToolRef(CONSTELLATION_SERVER, t.name) for t in tools_for(context)]
    return assembly


def _neighbour_connections(graph: Any, app_id: str) -> dict[str, list[ConnectorRef]]:
    """One hop: the connections of the applications it talks to."""
    return {peer: [r for r in connections_for(graph, peer) if r.category not in ("interface", "directory")]
            for peer in links.neighbour_apps(graph, app_id)}


def _connected_vendors(vendors: VendorStore, refs: list[ConnectorRef],
                       peer_refs: dict[str, list[ConnectorRef]]) -> list[Vendor]:
    """The added vendors these connections name, each once, in first-seen order."""
    wanted: dict[str, Vendor | None] = {}
    for ref in [*refs, *(r for found in peer_refs.values() for r in found)]:
        if ref.vendor_id and ref.vendor_id not in wanted:
            try:
                wanted[ref.vendor_id] = vendors.get(ref.vendor_id)
            except VendorNotFound:
                wanted[ref.vendor_id] = None
    return [v for v in wanted.values() if v is not None]


async def _add_vendor(assembly: RunAssembly, database_url: str, vendor: Vendor,
                      granted: Callable[[str], bool]) -> str | None:
    """Add the vendor's servers, skills and tool permissions; returns why when the run cannot use it."""
    if vendor.status != "ready":
        return f"- {vendor.name} ({vendor.id}) is {vendor.status}: {STATUS_HELP.get(vendor.status, '')}"
    if PRIVATE_CATEGORIES & set(vendor.categories) and not granted(vendor.id):
        assembly.needs_grant.append(vendor.id)
        return (f"- {vendor.name} ({vendor.id}) holds private conversations; nobody has allowed "
                "reading it yet (a person answers the question grant:" + vendor.id + ")")
    try:
        configs = {server_key(vendor, name): await vendor_client.server_config(vendor.id, name, config,
                                                                               database_url)
                   for name, config in vendor.servers.items()}
    except (LoginExpired, SecretKeyMissing, ValueError) as exc:  # ValidationError is a ValueError
        return _require_login(vendor, database_url, exc)
    assembly.mcp_servers.update(configs)
    _permit_vendor(assembly, vendor)
    return None


def _require_login(vendor: Vendor, database_url: str, exc: Exception) -> str:
    """Expired, or the stored login cannot be read (secret key changed or unset, bad refresh reply): either way
    a person has to log in again, so say so on the vendors page too."""
    why = "its login expired" if isinstance(exc, LoginExpired) else "its stored login cannot be used"
    vendor_client.mark_needs_login(vendor.id, database_url, error=why)
    return f"- {vendor.name} ({vendor.id}): {why}; someone has to log in again"


def _permit_vendor(assembly: RunAssembly, vendor: Vendor) -> None:
    if vendor.plugin_dir is not None and vendor.skills:  # only skills are loaded from it
        assembly.skill_dirs.append(Path(vendor.plugin_dir))
    for tool in vendor.tools:
        ref = ToolRef(server_key(vendor, tool.server), tool.name)
        (assembly.allowed_tools if tool.access == "read" else assembly.blocked_tools).append(ref)
