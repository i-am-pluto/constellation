"""A package declared by a dependency file."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Pkg:
    path: str
    eco: str
    name: str  # application name
    key: str  # ecosystem-level identity used to resolve internal dependencies
    declared: bool  # name came from the file (not guessed from the directory)
    deps: list[str] = field(default_factory=list)  # dependency identities (same space as `key`)
    language: str = ""
