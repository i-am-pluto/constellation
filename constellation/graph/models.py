"""The graph's data model: nodes, edges, code facts, change events, and where each fact came from.

Node and edge types are data (the `node_types` and `edge_types` tables), so `Node.type` and `Edge.type` are plain
strings. `NodeType` and `EdgeType` name the built-in types so code can refer to them without typos; they are
`StrEnum`s, so `NodeType.APPLICATION == "application"`. Storage and merge rules live in store.py and service.py.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class NodeType(StrEnum):
    """The built-in node types (more can be added as rows of `node_types`)."""

    APPLICATION = "application"
    REPOSITORY = "repository"
    DEPLOYMENT = "deployment"
    CONNECTOR = "connector"
    PARTY = "party"  # props.kind = person | team
    TASK = "task"
    DOCUMENT = "document"
    INTERFACE = "interface"


class EdgeType(StrEnum):
    """The built-in edge types (more can be added as rows of `edge_types`)."""

    DEPENDS_ON = "depends_on"
    CALLED_BY = "called_by"
    DEPLOYED_AS = "deployed_as"
    CONTAINS = "contains"
    LOGS_IN = "logs_in"
    ALERTS_TO = "alerts_to"
    OWNED_BY = "owned_by"
    TRACKED_IN = "tracked_in"
    COSTS_IN = "costs_in"
    HOSTED_IN = "hosted_in"
    DOCUMENTED_IN = "documented_in"
    ROUTES_TO = "routes_to"
    NOTIFIES_VIA = "notifies_via"
    OBSERVED_IN = "observed_in"
    CONCERNS = "concerns"
    STORES_DATA_IN = "stores_data_in"
    SENDS_TO = "sends_to"
    RECEIVES_FROM = "receives_from"
    LISTED_IN = "listed_in"


class EdgeTypeSpec(BaseModel):
    """A built-in edge type and the node-type pairs it may join (seeded into `edge_types` by the migrations)."""

    name: EdgeType
    allowed: tuple[tuple[NodeType, NodeType], ...]
    description: str = ""

    def allows(self, src: NodeType, dst: NodeType) -> bool:
        return (src, dst) in self.allowed


_N = NodeType
_APP, _REPO, _DEP, _CON, _PTY, _TSK, _DOC = (
    _N.APPLICATION, _N.REPOSITORY, _N.DEPLOYMENT, _N.CONNECTOR, _N.PARTY, _N.TASK, _N.DOCUMENT,
)

EDGE_TYPE_REGISTRY: dict[EdgeType, EdgeTypeSpec] = {
    spec.name: spec
    for spec in (
        EdgeTypeSpec(name=EdgeType.DEPENDS_ON, allowed=((_APP, _APP), (_REPO, _REPO), (_DEP, _DEP)),
                     description="src needs dst to function (cross-service)"),
        EdgeTypeSpec(name=EdgeType.CALLED_BY, allowed=((_APP, _APP),),
                     description="src is called by dst"),
        EdgeTypeSpec(name=EdgeType.DEPLOYED_AS, allowed=((_APP, _DEP),),
                     description="application runs as deployment"),
        EdgeTypeSpec(name=EdgeType.CONTAINS, allowed=((_REPO, _APP), (_REPO, _DOC)),
                     description="repository contains application/document (monorepo)"),
        EdgeTypeSpec(name=EdgeType.LOGS_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="logs are searchable in logs_search connector; scope on edge props"),
        EdgeTypeSpec(name=EdgeType.ALERTS_TO, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="alerts for src come from alerting connector; routing key on edge props"),
        EdgeTypeSpec(name=EdgeType.OWNED_BY, allowed=((_APP, _PTY), (_REPO, _PTY), (_DEP, _PTY), (_DOC, _PTY)),
                     description="ownership"),
        EdgeTypeSpec(name=EdgeType.TRACKED_IN, allowed=((_APP, _CON), (_REPO, _CON), (_TSK, _CON)),
                     description="work is tracked in task_tracking connector"),
        EdgeTypeSpec(name=EdgeType.COSTS_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="cost data lives in cost_observability connector"),
        EdgeTypeSpec(name=EdgeType.HOSTED_IN, allowed=((_REPO, _CON), (_DEP, _CON)),
                     description="repo hosted in source_control connector / deployment hosted in cluster connector"),
        EdgeTypeSpec(name=EdgeType.DOCUMENTED_IN, allowed=((_APP, _DOC), (_REPO, _DOC), (_APP, _CON)),
                     description="documentation location"),
        EdgeTypeSpec(name=EdgeType.ROUTES_TO, allowed=((_CON, _CON),),
                     description="alerting connector routes into communication connector"),
        EdgeTypeSpec(name=EdgeType.NOTIFIES_VIA, allowed=((_APP, _CON), (_PTY, _CON)),
                     description="notifications go through communication connector"),
        EdgeTypeSpec(name=EdgeType.OBSERVED_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="runtime state observable in kubernetes_observability connector"),
        EdgeTypeSpec(name=EdgeType.CONCERNS, allowed=((_TSK, _APP), (_TSK, _REPO)),
                     description="task concerns an application or repository"),
        EdgeTypeSpec(name=EdgeType.STORES_DATA_IN, allowed=((_APP, _CON), (_DEP, _CON)),
                     description="src keeps its data in a database connector"),
        EdgeTypeSpec(name=EdgeType.SENDS_TO, allowed=((_APP, _N.INTERFACE),),
                     description="src calls, publishes to or writes to an interface"),
        EdgeTypeSpec(name=EdgeType.RECEIVES_FROM, allowed=((_APP, _N.INTERFACE),),
                     description="src serves, consumes or reads an interface"),
        EdgeTypeSpec(name=EdgeType.LISTED_IN, allowed=((_APP, _CON),),
                     description="src is described in a context directory"),
    )
}


# ---------------------------------------------------------------- source / rank

SOURCE_RE = re.compile(
    r"^(?:scanner:[a-z0-9_.-]+(?:\+tool:[a-z0-9_.-]+)?|model:[A-Za-z0-9_.:/-]+|user:[A-Za-z0-9_.@-]+)$"
)

RANK_USER, RANK_SCANNER, RANK_MODEL = 3, 2, 1


def scanner_source(name: str, tool: str | None = None) -> str:
    return f"scanner:{name}" + (f"+tool:{tool}" if tool else "")


def model_source(model_id: str) -> str:
    return f"model:{model_id}"


def user_source(user_id: str) -> str:
    return f"user:{user_id}"


def source_kind(source: str) -> Literal["user", "scanner", "model"]:
    if not SOURCE_RE.match(source):
        raise ValueError(f"invalid source {source!r}")
    return source.split(":", 1)[0]  # type: ignore[return-value]


def source_rank(source: str) -> int:
    """user > deterministic scanner > model."""
    return {"user": RANK_USER, "scanner": RANK_SCANNER, "model": RANK_MODEL}[source_kind(source)]


# ---------------------------------------------------------------- core models

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Metadata(BaseModel):
    confidence: float = Field(ge=0.0, le=1.0)
    source: str
    last_verified_at: datetime = Field(default_factory=_utcnow)
    locked: bool = False
    tombstoned: bool = False

    @field_validator("source")
    @classmethod
    def _check_source(cls, v: str) -> str:
        source_kind(v)
        return v


TYPE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class Node(Metadata):
    """A thing in the graph. `type` is any name listed in the `node_types` table; `NodeType` holds the built-ins."""

    id: str  # "<node_type>:<natural_key>", stable so scans are idempotent
    type: str
    name: str
    props: dict[str, Any] = Field(default_factory=dict)

    @field_validator("type", mode="before")
    @classmethod
    def _plain_type_name(cls, v: Any) -> str:
        name = str(v)
        if not TYPE_NAME_RE.match(name):
            raise ValueError(f"node type must be lower_snake_case, got {name!r}")
        return name

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        head, sep, key = v.partition(":")
        if not sep or not key or not TYPE_NAME_RE.match(head):
            raise ValueError(f"node id must be '<node_type>:<natural_key>', got {v!r}")
        return v

    def model_post_init(self, _ctx: Any) -> None:
        if not self.id.startswith(f"{self.type}:"):
            raise ValueError(f"node id {self.id!r} does not match type {self.type!r}")


def edge_id(type_: str, src: str, dst: str) -> str:
    """Deterministic edge id so rescans are idempotent."""
    return f"{type_}:{src}>{dst}"


class Edge(Metadata):
    """A typed relation between two nodes. `type` is any name in the `edge_types` table.

    `connection_info` is only used on edges that lead to a connector: a short markdown note (optionally with a
    YAML header) telling the agent how this application uses that tool, such as which pages hold its docs.
    """

    id: str = ""
    type: str
    src: str
    dst: str
    props: dict[str, Any] = Field(default_factory=dict)
    connection_info: str = ""

    @field_validator("type", mode="before")
    @classmethod
    def _plain_type_name(cls, v: Any) -> str:
        name = str(v)
        if not TYPE_NAME_RE.match(name):
            raise ValueError(f"edge type must be lower_snake_case, got {name!r}")
        return name

    def model_post_init(self, _ctx: Any) -> None:
        if not self.id:
            self.id = edge_id(self.type, self.src, self.dst)


class CodeFact(Metadata):
    """Code-level fact (symbol, call, import...). Lives in code_facts, keyed to a Repository."""

    repo_id: str  # Repository node id
    kind: str  # e.g. symbol | call | import | route
    key: str  # stable natural key within (repo_id, kind)
    path: str | None = None
    props: dict[str, Any] = Field(default_factory=dict)


class GraphEvent(BaseModel):
    """Append-only change record (graph_events)."""

    seq: int | None = None
    at: datetime = Field(default_factory=_utcnow)
    actor: str  # a source string
    action: Literal["create", "update", "tombstone", "restore", "lock", "reject"]
    target_kind: Literal["node", "edge", "code_fact"]
    target_id: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


class EdgeTypeInfo(BaseModel):
    """One row of the `edge_types` table: name, the vendor category it leads to (if any), and allowed pairs."""

    name: str
    category: str | None = None
    description: str = ""
    pairs: list[tuple[str, str]] = Field(default_factory=list)


class TypeRegistry(BaseModel):
    """Every node type and edge type the database knows, as read from `node_types` and `edge_types`."""

    node_types: list[str] = Field(default_factory=list)
    edge_types: list[EdgeTypeInfo] = Field(default_factory=list)


class Subgraph(BaseModel):
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
