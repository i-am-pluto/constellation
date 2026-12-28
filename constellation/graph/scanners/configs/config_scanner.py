"""The base of the config scanners: which files to read, and reading them."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import tomllib
from typing import Any, ClassVar
import xml.etree.ElementTree as ET

import yaml

from constellation.graph.scanners.configs.builder import Builder
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.walker import walk_repo


PARSE_ERRORS = (yaml.YAMLError, tomllib.TOMLDecodeError, ET.ParseError, ValueError, UnicodeError)


def load_yaml(text: str) -> Any:
    return yaml.safe_load(text)


class ConfigScanner(Scanner):
    """Base: subclasses define `name`, `matches(rel)` and `parse(ctx, rel, text, b)`."""

    name: ClassVar[str]

    @staticmethod
    def matches(rel: str) -> bool:  # overridden
        return False

    def candidates(self, ctx: RepoContext, changed_files: Sequence[str] | None) -> list[str]:
        paths = [e.path for e in walk_repo(ctx.root)] if changed_files is None else list(changed_files)
        root = Path(ctx.root)
        return sorted(p for p in set(paths) if self.matches(p) and (root / p).is_file())

    def supports(self, repo_ctx: RepoContext) -> bool:
        return bool(self.candidates(repo_ctx, None))

    def parse(self, ctx: RepoContext, rel: str, text: str, b: Builder) -> None:
        raise NotImplementedError

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        b = Builder(self.name)
        for rel in self.candidates(repo_ctx, changed_files):
            text = (Path(repo_ctx.root) / rel).read_text(encoding="utf-8", errors="replace")
            try:
                self.parse(repo_ctx, rel, text, b)
            except PARSE_ERRORS:
                continue  # malformed config: skip the file, never abort the scan
        return b.result()
