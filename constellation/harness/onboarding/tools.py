"""Layer-2 tool registry: the generic harness tools, with a required `path` on graph writes.

The path records how the agent obtained a fact (own scan, adapter, file read, inference) and is
written into the source as `model:<id>:<path>`.
"""

from __future__ import annotations

import re
from typing import Any

from constellation.connectors.scrub import scrub_obj
from constellation.graph.models import SOURCE_RE, Edge, EdgeType, Node, NodeType
from constellation.harness.base import ToolSpec
from constellation.harness.tools import HarnessTools, ToolRegistry

_BAD = re.compile(r"[^A-Za-z0-9_.:/-]+")


def source_with_path(base_source: str, path: str) -> str:
    """`model:<id>` + path -> `model:<id>:<path>`; raises ValueError when no usable path is given."""
    clean = _BAD.sub("-", (path or "").strip()).strip("-:/")[:80]
    if not clean:
        raise ValueError("`path` is required: say how you obtained this fact (e.g. scan/tree-sitter, "
                         "tool/<adapter>, read/<file>, infer)")
    source = f"{base_source}:{clean}"
    if not SOURCE_RE.match(source):
        raise ValueError(f"invalid path {path!r}")
    return source


class OnboardingTools(HarnessTools):
    def graph_upsert_node(self, a: dict[str, Any]) -> Any:
        src = source_with_path(self.source, a.get("path", ""))
        node = Node(id=a["id"], type=NodeType(a["type"]), name=scrub_obj(a["name"]),
                    props=scrub_obj(a.get("props") or {}), confidence=self._conf(a), source=src)
        return self.graph.upsert_node(node, actor=src)

    def graph_upsert_edge(self, a: dict[str, Any]) -> Any:
        src = source_with_path(self.source, a.get("path", ""))
        edge = Edge(type=EdgeType(a["type"]), src=a["src"], dst=a["dst"], props=scrub_obj(a.get("props") or {}),
                    confidence=self._conf(a), source=src)
        return self.graph.upsert_edge(edge, actor=src)

    def registry(self) -> ToolRegistry:
        r = super().registry()
        path = {"type": "string", "description": "How you got this fact: scan/tree-sitter, tool/<adapter>, "
                                                 "read/<file>, infer. Becomes part of the source."}
        for name, fn in (("graph_upsert_node", self.graph_upsert_node), ("graph_upsert_edge", self.graph_upsert_edge)):
            spec = r.spec(name)
            schema = {**spec.input_schema, "properties": {**spec.input_schema["properties"], "path": path},
                      "required": [*spec.input_schema.get("required", []), "path"]}
            r.register(ToolSpec(name=name, description=spec.description + " `path` is required.",
                                input_schema=schema), fn)
        return r


ASK_USER_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["confirm_fact", "free_text", "privacy_grant"]},
        "text": {"type": "string", "description": "One short, specific question."},
        "proposed": {"type": "object", "description": "confirm_fact: the node or edge you propose; "
                                                      "privacy_grant: {\"source\": \"<private source>\"}."},
        "target_id": {"type": "string", "description": "Node or edge id a confirm_fact answer applies to."},
    },
    "required": ["kind", "text"],
}


def onboarding_registry(graph: Any, session: Any = None, **kw: Any) -> ToolRegistry:
    """Tool registry for the layer-2 agent (use it to build the harness runtime).

    `session` (a SessionContext: broker, events, jobs, questions, job_id) adds the async `ask_user` tool."""
    tools = OnboardingTools(graph, **kw)
    r = tools.registry()
    if session is not None:
        from constellation.harness.onboarding.ask import AskUser

        ask = AskUser(session.broker, session.events, session.jobs, session.questions, tools.gate, session.job_id)
        r.register_async(ToolSpec(
            name="ask_user",
            description="Ask the person one short question and wait for the answer. Use it for missing or "
                        "low-confidence facts you cannot read from the repo, and before reading a private source.",
            input_schema=ASK_USER_SCHEMA), ask)
    return r
