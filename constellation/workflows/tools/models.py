"""Who calls a tool, what a tool is, what it works with and what a run gets."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from constellation.agent.harness.models import ToolRef


class RunContext(BaseModel):
    run_id: str
    chat_id: str | None = None  # set for chat turns: proposals go to this chat
    job_id: str | None = None  # set for onboarding runs
    loop_id: str | None = None  # set for scheduled runs: nobody is there, so nothing gets started
    application_id: str | None = None  # the application the run is about, if any
    repo_root: str | None = None  # onboarding: the checkout the agent may read files from
    may_write_model_facts: bool = False  # onboarding may record facts (as model facts); chat only proposes
    model_id: str = "claude"  # appears in the source of recorded facts: model:<model_id>:<how>


@dataclass
class ToolCall:
    """What a handler receives: the shared services, who is calling, and the arguments."""

    services: Any  # ToolServices, below
    context: RunContext
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    properties: dict[str, Any]
    required: list[str]
    read_only: bool
    handler: Callable[[ToolCall], Any]
    available: Callable[[RunContext], bool] = field(default=lambda context: True)

    @property
    def input_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.properties, "required": self.required}


class RunAssembly(BaseModel):
    """What one harness run gets: servers, skill folders, tool permissions and a short index for the prompt."""

    mcp_servers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    skill_dirs: list[Path] = Field(default_factory=list)
    allowed_tools: list[ToolRef] = Field(default_factory=list)
    blocked_tools: list[ToolRef] = Field(default_factory=list)
    prompt_skill_index: str = ""
    needs_grant: list[str] = Field(default_factory=list)  # private vendors left out until someone allows them


@dataclass
class ToolServices:
    """What the tools work with. `start_scan(path, name) -> job id` is set by the app when scanning is on."""

    graph: Any
    questions: Any
    proposals: Any
    start_scan: Callable[[str, str | None], str] | None = None
    vendors: Any = None  # VendorStore, for the connection tools
    loops: Any = None  # LoopStore, for the loop tools
