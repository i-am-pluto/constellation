"""Generic agent-facing connector helpers (T20).

Nothing here knows a specific plugin, script path or command line: the agent picks the method or
script (guided by the skill chain) and these helpers only resolve, validate and execute.
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from constellation.connectors.base import ConnectorRef, SkillChain
from constellation.connectors.registry import Registry, RegistryError, default_registry
from constellation.connectors.scrub import scrub
from constellation.connectors.skillchain import resolve

_ROUTES_TO = "routes_to"


class ToolError(Exception):
    pass


class ConnectorTools:
    def __init__(self, graph: Any, registry: Registry | None = None) -> None:
        """graph: anything with get_node(id) and list_edges(src=..., type=...) (GraphService/Repository)."""
        self.graph = graph
        self.registry = registry or default_registry()

    # -- lookup ------------------------------------------------------------------------------
    def _edges_from(self, src: str) -> list[Any]:
        return [e for e in self.graph.list_edges(src=src) if not getattr(e, "tombstoned", False)]

    def _node(self, node_id: str) -> Any:
        node = self.graph.get_node(node_id)
        if node is None:
            raise ToolError(f"unknown node {node_id!r}")
        return node

    def _edge(self, app_id: str, connector_id: str) -> Any:
        edges = [e for e in self._edges_from(app_id) if e.dst == connector_id]
        if not edges:
            raise ToolError(f"no edge from {app_id} to {connector_id}")
        return edges[0]

    def list_connectors(self, app_id: str) -> list[ConnectorRef]:
        refs: list[ConnectorRef] = []
        for edge in self._edges_from(app_id):
            if not edge.dst.startswith("connector:") or str(getattr(edge.type, "value", edge.type)) == _ROUTES_TO:
                continue
            node = self.graph.get_node(edge.dst)
            if node is None or getattr(node, "tombstoned", False):
                continue
            p = node.props
            refs.append(ConnectorRef(
                node_id=node.id, category=p.get("category", ""), subtype=p.get("subtype", ""),
                endpoint_ref=p.get("endpoint_ref", ""), scope=dict(edge.props),
                app_skill=edge.props.get("skill") or self._node(app_id).props.get("skill")))
        return refs

    def resolve_skill_chain(self, app_id: str, connector_id: str) -> SkillChain:
        return resolve(self._node(app_id), self._node(connector_id), self._edge(app_id, connector_id), self.registry)

    # -- generic method call -----------------------------------------------------------------
    def call_method(self, app_id: str, connector_id: str, method: str, **kwargs: Any) -> Any:
        """Call any public plugin method by name. `scope` (edge props) is injected when the
        method takes a `scope` parameter and the caller did not supply one."""
        if method.startswith("_"):
            raise ToolError("private methods are not callable")
        conn, edge = self._node(connector_id), self._edge(app_id, connector_id)
        p = conn.props
        try:
            plugin = self.registry.instantiate(p["category"], p["subtype"], p.get("endpoint_ref", ""))
        except (KeyError, RegistryError) as exc:
            raise ToolError(str(exc)) from exc
        fn = getattr(plugin, method, None)
        if fn is None or not callable(fn):
            raise ToolError(f"{p['category']}/{p['subtype']} has no method {method!r}")
        if "scope" in inspect.signature(fn).parameters and "scope" not in kwargs:
            kwargs["scope"] = dict(edge.props)
        return fn(**kwargs)

    # -- generic script runner ---------------------------------------------------------------
    def run_script(self, category: str, subtype: str, script: str, args: list[str] | None = None,
                   scope: dict[str, Any] | None = None, endpoint_ref: str = "", timeout: float = 60.0) -> dict[str, Any]:
        info = self.registry.plugin(category, subtype)
        path = safe_script_path(info.plugin_dir, script)
        env = os.environ.copy()
        env["CONSTELLATION_SCOPE"] = json.dumps(scope or {})
        env["CONSTELLATION_ENDPOINT_REF"] = endpoint_ref  # a NAME, never a secret value
        cmd = _command_for(path) + [str(a) for a in (args or [])]
        try:
            proc = subprocess.run(cmd, cwd=info.plugin_dir, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ToolError(f"script {script!r} timed out after {timeout}s") from None
        return {"returncode": proc.returncode, "stdout": scrub(proc.stdout), "stderr": scrub(proc.stderr)}


def safe_script_path(plugin_dir: Path, script: str) -> Path:
    """Resolve `script` inside <plugin_dir>/scripts; reject escapes (.., absolute, symlinks out)."""
    scripts = (plugin_dir / "scripts").resolve()
    if not scripts.is_dir():
        raise ToolError("plugin has no scripts directory")
    if not script or Path(script).is_absolute():
        raise ToolError("script must be a relative path inside scripts/")
    path = (scripts / script).resolve()
    if not path.is_relative_to(scripts):
        raise ToolError("script path escapes the plugin scripts directory")
    if not path.is_file():
        raise ToolError(f"no such script: {script}")
    return path


def _command_for(path: Path) -> list[str]:
    if path.suffix == ".py":
        return [sys.executable, str(path)]
    if path.suffix == ".sh":
        return ["bash", str(path)]
    if os.access(path, os.X_OK):
        return [str(path)]
    raise ToolError(f"don't know how to run {path.name}: use .py, .sh or an executable file")
