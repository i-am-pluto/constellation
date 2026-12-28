"""Context directories: a repository that describes many applications, added once and read by any run.

Each one is a vendor of category `directory` (the bundled read-only context-repo connector) plus a connector
node that says who it is for (`scope`: all applications, or only those with a `listed_in` edge) and, when the
repository has no guide of its own, how to read it.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any

from constellation.shared.config import data_dir
from constellation.integrations.connectors import catalog
from constellation.shared.safe_files import validate_repo_url
from constellation.integrations.vendors import service as vendor_service
from constellation.integrations.vendors.exceptions import VendorNotFound

CATEGORY = "directory"
CATALOG_ID = "context-repo"


def node_id(vendor_id: str) -> str:
    return f"connector:directory-{vendor_id}"


def existing(vendors: Any, name: str) -> Any:
    """The directory of this name, or None. Raises ValueError when the name belongs to another connection."""
    try:
        vendor = vendors.get(vendor_service.slug(name))
    except VendorNotFound:
        return None
    if CATEGORY not in vendor.categories:
        raise ValueError(f"a connection called {name!r} already exists and is not a directory")
    return vendor


def check_location(location: str) -> tuple[str, bool]:
    """(location, whether it is a URL to clone). Raises ValueError for anything else."""
    if not os.path.isabs(location):
        return validate_repo_url(location), True
    root = Path(os.path.realpath(os.environ.get("CONSTELLATION_REPOS_ROOT") or "/repos"))
    path = Path(os.path.realpath(location))
    if not path.is_relative_to(root) or not path.is_dir():
        raise ValueError(f"the folder must exist under {root}")
    return str(path), False


def _clone(url: str, vendor_id: str) -> str:
    dest = data_dir() / "directories" / vendor_id
    if not (dest / ".git").is_dir():
        dest.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["git", "clone", "--depth", "1", "--quiet", "--", url, str(dest)],
                              capture_output=True, timeout=600, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if done.returncode:
            raise ValueError("could not clone that repository; check the URL and this machine's access to it")
    return str(dest)


async def add(graph: Any, vendors: Any, name: str, location: str = "", *, app_ids: list[str] | None = None,
              guide: str = "", by: str) -> Any:
    """Add a directory, or change one already added. `app_ids` None keeps who it is for (all, when new); an empty
    list means all applications; otherwise those applications are linked to it."""
    _require_applications(graph, app_ids or [])
    vendor = existing(vendors, name)
    if vendor is None:
        vendor = await _add_vendor(vendors, name, location)
    _save_node(graph, vendor.id, name, app_ids, guide, by)
    for app_id in app_ids or []:  # shortcut: only adds links; delete a listed_in edge on the graph page to unlink
        graph.upsert_user_fact("edge", {"type": "listed_in", "src": app_id, "dst": node_id(vendor.id)}, by=by)
    return vendor


def _require_applications(graph: Any, app_ids: list[str]) -> None:
    for app_id in app_ids:
        node = graph.get_node(app_id)
        if node is None or node.type != "application":
            raise ValueError(f"no application {app_id!r}")


async def _add_vendor(vendors: Any, name: str, location: str) -> Any:
    """Add the bundled context-repo connector pointed at the folder, cloning it first when it is a URL."""
    location, is_url = check_location(location)
    env = {"CONTEXT_ROOT": location}
    if is_url:
        env = {"CONTEXT_ROOT": await asyncio.to_thread(_clone, location, vendor_service.slug(name)),
               "CONTEXT_PULL": "1"}
    entry = catalog.catalog_entry(CATALOG_ID)
    vendor = await vendor_service.add(vendors, source=entry["source"], kind=entry["kind"], name=name,
                                      categories=[CATEGORY], subtype=entry["id"])
    servers = {server: {**config, "env": {**(config.get("env") or {}), **env}}
               for server, config in vendor.servers.items()}
    return vendors.save(vendor.model_copy(update={"servers": servers}))


def _save_node(graph: Any, vendor_id: str, name: str, app_ids: list[str] | None, guide: str, by: str) -> None:
    """The directory's connector node: who it is for and how to read it."""
    old = graph.get_node(node_id(vendor_id))
    props = {**(old.props if old else {}), "vendor_id": vendor_id}
    if app_ids is not None or old is None:
        props["scope"] = "linked" if app_ids else "all"
    if guide:
        props["guide"] = guide
    graph.upsert_user_fact("node", {"id": node_id(vendor_id), "type": "connector", "name": name, "props": props},
                           by=by)


def visible_to(graph: Any, vendors: Any, app_id: str | None) -> list[Any]:
    """The directory vendors a run may read: all of them for a general chat, else those for every application
    and those this application is linked to."""
    found = []
    for vendor in vendors.list():
        if CATEGORY not in vendor.categories:
            continue
        node = graph.get_node(node_id(vendor.id))
        edge = graph.get_edge(f"listed_in:{app_id}>{node_id(vendor.id)}") if app_id else None
        linked = edge is not None and not edge.tombstoned
        if not app_id or node is None or node.props.get("scope") != "linked" or linked:
            found.append(vendor)
    return found
