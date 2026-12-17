"""Skill-chain resolver (T20): app (optional) -> category -> subtype -> edge params.

Skills guide; nothing here restricts what an agent may call.
"""

from __future__ import annotations

from typing import Any

from constellation.connectors.base import SkillChain
from constellation.connectors.registry import Registry, RegistryError, default_registry


class SkillChainError(Exception):
    pass


def _props(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj.get("props", obj) if "props" in obj else obj
    return dict(getattr(obj, "props", {}) or {})


def resolve(app_node: Any, connector_node: Any, edge: Any, registry: Registry | None = None) -> SkillChain:
    reg = registry or default_registry()
    cprops = _props(connector_node)
    category, subtype = cprops.get("category"), cprops.get("subtype")
    if not category or not subtype:
        raise SkillChainError("connector node props must carry category and subtype")
    try:
        cat = reg.category(category)
        plugin = reg.plugin(category, subtype)
    except RegistryError as exc:
        raise SkillChainError(str(exc)) from exc
    if cat.skill_path is None:
        raise SkillChainError(f"missing category skill: categories/{category}/SKILL.md")
    if plugin.skill_path is None:
        raise SkillChainError(f"missing subtype skill: {plugin.plugin_dir / 'SKILL.md'}")
    eprops = _props(edge)
    # edge-level app skill is more specific than the node-level one
    app_skill = eprops.get("skill") or _props(app_node).get("skill") or None
    params = {k: v for k, v in eprops.items() if k != "skill"}
    return SkillChain(app_skill=app_skill, category_skill=str(cat.skill_path),
                      subtype_skill=str(plugin.skill_path), edge_params=params)
