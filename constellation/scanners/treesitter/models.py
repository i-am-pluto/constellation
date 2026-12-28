"""What is extracted from one source file."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FileFacts:
    symbols: list[dict[str, Any]] = field(default_factory=list)  # name, qualname, symbol_kind, line
    imports: list[dict[str, Any]] = field(default_factory=list)  # module, line
    calls: list[dict[str, Any]] = field(default_factory=list)  # caller, callee, line
    routes: list[dict[str, Any]] = field(default_factory=list)  # method, route, handler, line
    http_calls: list[dict[str, Any]] = field(default_factory=list)  # method, url, line, caller
