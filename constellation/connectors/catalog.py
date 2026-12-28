"""The connectors Constellation knows, and the skills that explain them.

`<category>/<subtype>/subtype.json` describes one product a person can add in one step: a local bundle that ships
here and runs Constellation's local MCP server, or an official Claude plugin pinned to the commit the Claude
plugin marketplace pins (fetched when someone adds it, never at startup). Skills are stacked from the general to
the particular: node type (`nodes/<type>`), category (`<category>`), subtype (`<category>/<subtype>`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent
FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)


def _load_catalog() -> tuple[list[dict[str, Any]], dict[str, Path]]:
    local, remote, folders = [], [], {}
    for path in sorted(ROOT.glob("*/*/subtype.json"), key=lambda p: p.parent.name):
        meta = json.loads(path.read_text(encoding="utf-8"))
        folders[meta["id"]] = path.parent
        entry = {**meta, "kind": "plugin"}
        if meta["source"] == "local":
            local.append({**entry, "source": str(path.parent)})
        else:
            remote.append(entry)
    return local + remote, folders  # bundles that ship here first


CATALOG, _FOLDERS = _load_catalog()


def catalog_entry(catalog_id: str) -> dict[str, Any]:
    entry = next((e for e in CATALOG if e["id"] == catalog_id), None)
    if entry is None:
        raise KeyError(catalog_id)
    return entry


def subtype_names(subtype: str) -> set[str]:
    """Every name a subtype goes by (its id and aliases); empty when it is not in the catalog."""
    if subtype not in _FOLDERS:
        return set()
    return {subtype, *catalog_entry(subtype)["aliases"]}


def _skill(folder: Path) -> str | None:
    path = folder / "SKILL.md"
    if not path.is_file():
        return None
    return FRONTMATTER.sub("", path.read_text(encoding="utf-8")).strip()


def node_skill(node_type: str) -> str | None:
    """None for a node type without a skill (a custom one)."""
    return _skill(ROOT / "nodes" / node_type)


def category_skill(category: str) -> str | None:
    return _skill(ROOT / category)


def subtype_skill(subtype: str) -> str | None:
    folder = _FOLDERS.get(subtype)
    return _skill(folder) if folder else None
