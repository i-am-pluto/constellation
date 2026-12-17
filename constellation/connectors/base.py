"""Connector contracts (T00): Category, SubtypePlugin, ConnectorRef, SkillChain.

Category interface = abstract class under categories/<cat>/interface.py (+ SKILL.md).
Subtype plugin = directory plugins/<cat>/<subtype>/ with plugin.py, SKILL.md, optional scripts/.
Plugin Python is limited to auth, transport and typed category methods. Variable behaviour
(how to query, which script, which flags) lives in SKILL.md plus scripts/ and is chosen by the agent.
Skills guide, they do not restrict: every interface exposes a raw/free-form method.
"""

from __future__ import annotations

from abc import ABC
from pathlib import Path
from typing import Any, ClassVar, Mapping

from pydantic import BaseModel, Field

# Edge props of the Application->Connector edge: index pattern, namespace, dashboard filter,
# routing key, optional app-level "skill". Never credentials.
Scope = Mapping[str, Any]


class ConnectorRef(BaseModel):
    """Resolved connector: Connector node props + the Application->Connector edge props."""

    node_id: str  # "connector:<key>"
    category: str
    subtype: str
    endpoint_ref: str  # env var / secret-ref NAME only, never a secret value
    scope: dict[str, Any] = Field(default_factory=dict)  # edge props
    app_skill: str | None = None  # optional app-level skill (path or inline name), from node or edge


class SkillChain(BaseModel):
    """Skills in fixed load order: app (optional) -> category (required) -> subtype (required) -> edge params."""

    app_skill: str | None = None
    category_skill: str
    subtype_skill: str
    edge_params: dict[str, Any] = Field(default_factory=dict)

    def ordered(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        if self.app_skill:
            out.append(("app", self.app_skill))
        out.append(("category", self.category_skill))
        out.append(("subtype", self.subtype_skill))
        out.append(("edge_params", self.edge_params))
        return out


class Category(ABC):
    """Base of every category interface. Subclass in categories/<cat>/interface.py."""

    category: ClassVar[str]


class SubtypePlugin(ABC):
    """Base of every concrete plugin. Concrete classes also inherit their category interface:

        class MyPlugin(SubtypePlugin, LogsSearch): ...

    Credentials come from env or a secret-ref name (endpoint_ref); never stored in the graph.
    """

    category: ClassVar[str]
    subtype: ClassVar[str]

    def __init__(self, endpoint_ref: str) -> None:
        self.endpoint_ref = endpoint_ref

    @classmethod
    def plugin_dir(cls) -> Path:
        import inspect

        return Path(inspect.getfile(cls)).parent

    @classmethod
    def skill_path(cls) -> Path:
        return cls.plugin_dir() / "SKILL.md"

    @classmethod
    def scripts_dir(cls) -> Path:
        return cls.plugin_dir() / "scripts"
