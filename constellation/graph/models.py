"""The graph's data model: nodes, edges, code facts, change events, and where each fact came from.

Node and edge types are data (the `node_types` and `edge_types` tables), so `Node.type` and `Edge.type` are plain
strings. `NodeType` and `EdgeType` name the built-in types so code can refer to them without typos; they are
`StrEnum`s, so `NodeType.APPLICATION == "application"`. Storage and merge rules live in store.py and service.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass
class ConnectorLink:
    node: Node
    edge: Edge  # edge.props carries the application scope


@dataclass
class ApplicationWalk:
    application: Node
    repositories: list[Node] = field(default_factory=list)
    log_connectors: list[ConnectorLink] = field(default_factory=list)
    owners: list[Node] = field(default_factory=list)
    # owner party id -> communication connectors the owner is notified via
    owner_channels: dict[str, list[ConnectorLink]] = field(default_factory=dict)


class Writer(BaseModel):
    actor: str
    trusted: bool  # trusted agent: may write with its own (non-user) source


LOW_CONFIDENCE = 0.7  # facts below this are shown as doubtful
