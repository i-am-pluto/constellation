"""Generic agent tools (T40): graph read/write, scanners, connectors, skill chain, skill scripts.

Nothing here names a plugin or scanner: scanners come from `discover()`, connectors from
`ConnectorTools`, and the agent picks methods/scripts guided by skills. Graph writes carry source
`model:<id>`, capped confidence, and scrubbed text. Private sources go through the PrivacyGate.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from constellation.connectors.scrub import scrub_obj
from constellation.connectors.tools import ConnectorTools, ToolError
from constellation.graph.models import Edge, EdgeType, Node, NodeType, model_source
from constellation.harness.base import ToolSpec
from constellation.harness.privacy import PrivacyDenied, PrivacyGate, private_source_for
from constellation.scanners.base import RepoContext
from constellation.scanners.importer import import_scan
from constellation.scanners.registry import ScannerRegistry, discover

MODEL_MAX_CONFIDENCE = 0.85  # model-inferred facts stay below deterministic scanner facts
MODEL_DEFAULT_CONFIDENCE = 0.6


def to_jsonable(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


class ToolRegistry:
    """name -> (ToolSpec, sync handler(args) -> json-able). Errors become {"error": ...}."""

    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolSpec, Callable[[dict[str, Any]], Any]]] = {}

    def register(self, spec: ToolSpec, handler: Callable[[dict[str, Any]], Any]) -> None:
        self._tools[spec.name] = (spec, handler)

    def register_async(self, spec: ToolSpec, handler: Callable[[dict[str, Any]], Awaitable[Any]]) -> None:
        """Register a coroutine handler; call it with `acall` (plain `call` reports an error)."""
        self._tools[spec.name] = (spec, handler)

    def specs(self) -> list[ToolSpec]:
        return [s for s, _ in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    def spec(self, name: str) -> ToolSpec:
        return self._tools[name][0]

    def select(self, names: list[str]) -> ToolRegistry:
        sub = ToolRegistry()
        for n in names:
            if n in self._tools:
                sub._tools[n] = self._tools[n]
        return sub

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        if name not in self._tools:
            return {"error": f"unknown tool {name!r}"}
        handler = self._tools[name][1]
        if inspect.iscoroutinefunction(handler) or inspect.iscoroutinefunction(getattr(handler, "__call__", None)):
            return {"error": f"tool {name!r} is async: use acall"}
        try:
            return {"result": to_jsonable(handler(dict(args or {})))}
        except PrivacyDenied as exc:
            return {"error": str(exc), "denied": True, "source": exc.source}
        except Exception as exc:  # tool errors go back to the model, not up the stack
            return {"error": f"{type(exc).__name__}: {exc}"}

    async def acall(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Like `call`, but awaits coroutine handlers; sync handlers behave exactly as in `call`."""
        if name not in self._tools:
            return {"error": f"unknown tool {name!r}"}
        handler = self._tools[name][1]
        if not (inspect.iscoroutinefunction(handler) or inspect.iscoroutinefunction(getattr(handler, "__call__", None))):
            return self.call(name, args)
        try:
            return {"result": to_jsonable(await handler(dict(args or {})))}
        except PrivacyDenied as exc:
            return {"error": str(exc), "denied": True, "source": exc.source}
        except Exception as exc:  # CancelledError is BaseException and propagates
            return {"error": f"{type(exc).__name__}: {exc}"}


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


_S, _O, _N = {"type": "string"}, {"type": "object"}, {"type": "number"}


class HarnessTools:
    def __init__(self, graph: Any, *, model_id: str = "claude", scanners: ScannerRegistry | None = None,
                 connectors: ConnectorTools | None = None, gate: PrivacyGate | None = None) -> None:
        """graph: GraphService (needs get/list/upsert_*, neighbors, subgraph, and `store` for scans)."""
        self.graph = graph
        self.source = model_source(model_id)
        self._scanners = scanners
        self.connectors = connectors or ConnectorTools(graph)
        self.gate = gate or PrivacyGate()

    @property
    def scanners(self) -> ScannerRegistry:
        if self._scanners is None:
            self._scanners = discover()
        return self._scanners

    # -- graph --------------------------------------------------------------------------------
    def graph_get_node(self, a: dict[str, Any]) -> Any:
        return self.graph.get_node(a["id"])

    def graph_list_nodes(self, a: dict[str, Any]) -> Any:
        t = NodeType(a["type"]) if a.get("type") else None
        return self.graph.list_nodes(type=t, min_conf=float(a.get("min_conf", 0.0)), limit=int(a.get("limit", 100)))

    def graph_neighbors(self, a: dict[str, Any]) -> Any:
        return self.graph.neighbors(a["id"])

    def graph_subgraph(self, a: dict[str, Any]) -> Any:
        return self.graph.subgraph(a["root"], depth=int(a.get("depth", 1)), min_conf=float(a.get("min_conf", 0.0)))

    def _conf(self, a: dict[str, Any]) -> float:
        return max(0.0, min(float(a.get("confidence", MODEL_DEFAULT_CONFIDENCE)), MODEL_MAX_CONFIDENCE))

    def graph_upsert_node(self, a: dict[str, Any]) -> Any:
        node = Node(id=a["id"], type=NodeType(a["type"]), name=scrub_obj(a["name"]),
                    props=scrub_obj(a.get("props") or {}), confidence=self._conf(a), source=self.source)
        return self.graph.upsert_node(node, actor=self.source)

    def graph_upsert_edge(self, a: dict[str, Any]) -> Any:
        edge = Edge(type=EdgeType(a["type"]), src=a["src"], dst=a["dst"],
                    props=scrub_obj(a.get("props") or {}), confidence=self._conf(a), source=self.source)
        return self.graph.upsert_edge(edge, actor=self.source)

    # -- scanners -----------------------------------------------------------------------------
    def list_scanners(self, a: dict[str, Any]) -> Any:
        return [{"name": s.name, "doc": inspect.getdoc(type(s)) or ""} for s in self.scanners.list()]

    def run_scanner(self, a: dict[str, Any]) -> Any:
        name = a["name"]
        self.gate.check(private_source_for(subtype=name))
        scanner = self.scanners.get(name)
        ctx = RepoContext(root=Path(a["root"]), repo_id=a["repo_id"], name=a.get("repo_name") or a["repo_id"],
                          remote_url=a.get("remote_url"), head_sha=a.get("head_sha"))
        if not scanner.supports(ctx):
            return {"supported": False}
        result = scanner.scan(ctx, a.get("changed_files"))
        out: dict[str, Any] = {"supported": True, "nodes": len(result.nodes), "edges": len(result.edges),
                               "code_facts": len(result.code_facts)}
        if a.get("import", True):
            stats = import_scan(ctx, name, result, a.get("changed_files"), svc=self.graph)
            out["imported"] = {"nodes": stats.nodes, "edges": stats.edges, "code_facts": stats.code_facts,
                               "errors": stats.errors}
        return out

    # -- connectors / skills ------------------------------------------------------------------
    def _check_connector(self, connector_id: str) -> None:
        node = self.graph.get_node(connector_id)
        if node is not None:
            self.gate.check_connector(node.props.get("category", ""), node.props.get("subtype", ""))

    def list_connectors(self, a: dict[str, Any]) -> Any:
        return self.connectors.list_connectors(a["app_id"])

    def resolve_skill_chain(self, a: dict[str, Any]) -> Any:
        chain = self.connectors.resolve_skill_chain(a["app_id"], a["connector_id"])
        out = chain.model_dump(mode="json")
        for key in ("app_skill", "category_skill", "subtype_skill"):
            val = out.get(key)
            if val and Path(val).is_file():
                out[key + "_text"] = Path(val).read_text(encoding="utf-8")
        return out

    def call_connector(self, a: dict[str, Any]) -> Any:
        self._check_connector(a["connector_id"])
        res = self.connectors.call_method(a["app_id"], a["connector_id"], a["method"], **(a.get("args") or {}))
        return scrub_obj(to_jsonable(res))

    def run_skill_script(self, a: dict[str, Any]) -> Any:
        self.gate.check_connector(a["category"], a["subtype"])
        return self.connectors.run_script(a["category"], a["subtype"], a["script"], a.get("args"),
                                          scope=a.get("scope"), endpoint_ref=a.get("endpoint_ref", ""))

    # -- registry -----------------------------------------------------------------------------
    def registry(self) -> ToolRegistry:
        r = ToolRegistry()
        add = lambda n, d, props, req, fn: r.register(ToolSpec(name=n, description=d, input_schema=_schema(props, req)), fn)  # noqa: E731
        add("graph_get_node", "Get one graph node by id.", {"id": _S}, ["id"], self.graph_get_node)
        add("graph_list_nodes", "List nodes, optionally by type and min confidence.",
            {"type": _S, "min_conf": _N, "limit": _N}, [], self.graph_list_nodes)
        add("graph_neighbors", "Edges and nodes adjacent to a node.", {"id": _S}, ["id"], self.graph_neighbors)
        add("graph_subgraph", "Subgraph around a root node.", {"root": _S, "depth": _N, "min_conf": _N}, ["root"],
            self.graph_subgraph)
        add("graph_upsert_node", "Write a node (source model:<id>, confidence capped, text scrubbed).",
            {"id": _S, "type": _S, "name": _S, "props": _O, "confidence": _N}, ["id", "type", "name"],
            self.graph_upsert_node)
        add("graph_upsert_edge", "Write an edge (source model:<id>, confidence capped, text scrubbed).",
            {"type": _S, "src": _S, "dst": _S, "props": _O, "confidence": _N}, ["type", "src", "dst"],
            self.graph_upsert_edge)
        add("list_scanners", "List available deterministic scanners.", {}, [], self.list_scanners)
        add("run_scanner", "Run a scanner on a checkout and import its result into the graph.",
            {"name": _S, "root": _S, "repo_id": _S, "repo_name": _S, "changed_files": {"type": "array"},
             "import": {"type": "boolean"}}, ["name", "root", "repo_id"], self.run_scanner)
        add("list_connectors", "Connectors attached to an application, with edge scope.", {"app_id": _S},
            ["app_id"], self.list_connectors)
        add("resolve_skill_chain", "Skill chain (app, category, subtype, edge params) for a connector.",
            {"app_id": _S, "connector_id": _S}, ["app_id", "connector_id"], self.resolve_skill_chain)
        add("call_connector", "Call any public connector plugin method by name.",
            {"app_id": _S, "connector_id": _S, "method": _S, "args": _O}, ["app_id", "connector_id", "method"],
            self.call_connector)
        add("run_skill_script", "Run a helper script shipped in a plugin's scripts/ directory.",
            {"category": _S, "subtype": _S, "script": _S, "args": {"type": "array"}, "scope": _O,
             "endpoint_ref": _S}, ["category", "subtype", "script"], self.run_skill_script)
        return r


__all__ = ["HarnessTools", "ToolRegistry", "ToolError", "to_jsonable", "MODEL_MAX_CONFIDENCE"]
