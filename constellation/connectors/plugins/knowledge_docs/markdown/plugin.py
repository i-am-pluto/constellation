"""Markdown-in-repo knowledge_docs plugin: local directory / git checkout. No network, no credentials."""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from constellation.connectors.base import Scope, SubtypePlugin
from constellation.connectors.categories.knowledge_docs.interface import KnowledgeDocs

BEGIN = "<!-- constellation:begin -->"
END = "<!-- constellation:end -->"
DEFAULT_GLOBS = ["**/*.md", "**/*.markdown"]
READ_ONLY_GIT = {"log", "show", "blame", "diff", "ls-files", "status", "rev-parse", "grep", "shortlog"}


class MarkdownPlugin(SubtypePlugin, KnowledgeDocs):
    category = "knowledge_docs"
    subtype = "markdown"
    config_schema = {
        "endpoint_ref": "env var NAME holding the docs/repo root directory",
        "scope": {"path": "optional sub-directory", "globs": "optional list of glob patterns"},
    }

    # -- helpers -----------------------------------------------------------------------------
    def _root(self) -> Path:
        value = os.environ.get(self.endpoint_ref)
        if not value:
            raise RuntimeError(f"env var {self.endpoint_ref!r} is not set")
        root = Path(value).resolve()
        if not root.is_dir():
            raise RuntimeError(f"root from {self.endpoint_ref!r} is not a directory")
        return root

    def _resolve(self, rel: str) -> Path:
        root = self._root()
        p = (root / rel).resolve()
        if p != root and root not in p.parents:
            raise ValueError(f"path escapes root: {rel!r}")
        return p

    def _base(self, scope: Scope) -> str:
        return str(scope.get("path") or "").strip("/")

    def _ref(self, scope: Scope, doc_ref: str) -> Path:
        return self._resolve(doc_ref)

    def _files(self, scope: Scope, prefix: str = "") -> list[Path]:
        root = self._root()
        base = self._resolve(self._base(scope))
        found: set[Path] = set()
        for pat in scope.get("globs") or DEFAULT_GLOBS:
            found.update(f for f in base.glob(pat) if f.is_file() and ".git" not in f.relative_to(root).parts)
        return sorted(f for f in found if f.relative_to(root).as_posix().startswith(prefix.lstrip("/")))

    @staticmethod
    def _text(p: Path) -> str:
        return p.read_text(encoding="utf-8", errors="replace")

    def _git(self, args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(self._root()), *args], capture_output=True, text=True, timeout=30)

    # -- plugin API --------------------------------------------------------------------------
    def verify(self) -> dict[str, Any]:
        try:
            root = self._root()
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "git": (root / ".git").exists(), "docs": len(self._files({}))}

    def list_docs(self, scope: Scope, prefix: str = "") -> list[dict[str, Any]]:
        root = self._root()
        out = []
        for f in self._files(scope, prefix):
            m = re.search(r"^#\s+(.+)$", self._text(f), re.M)
            out.append({"ref": f.relative_to(root).as_posix(), "title": m.group(1).strip() if m else f.stem,
                        "size": f.stat().st_size})
        return out

    def read(self, scope: Scope, doc_ref: str) -> str:
        return self._text(self._ref(scope, doc_ref))

    def last_updated(self, scope: Scope, doc_ref: str) -> datetime | None:
        p = self._ref(scope, doc_ref)
        if not p.is_file():
            return None
        rel = p.relative_to(self._root()).as_posix()
        try:
            out = self._git(["log", "-1", "--format=%cI", "--", rel]).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        if out:
            return datetime.fromisoformat(out)
        return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)

    def draft_update(self, scope: Scope, doc_ref: str, graph_facts: dict[str, Any]) -> str:
        p = self._ref(scope, doc_ref)
        current = self._text(p) if p.is_file() else ""
        lines = [BEGIN, "## Graph facts (generated; edit via Constellation)"]
        for key in sorted(graph_facts):
            val = graph_facts[key]
            if isinstance(val, (list, tuple)):
                val = ", ".join(str(v) for v in val)
            lines.append(f"- **{key}**: {val}")
        lines.append(END)
        block = "\n".join(lines)
        pat = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
        if pat.search(current):
            return pat.sub(lambda _: block, current, count=1)
        sep = "" if not current else ("\n" if current.endswith("\n") else "\n\n")
        return f"{current}{sep}\n{block}\n" if current else f"{block}\n"

    def write(self, scope: Scope, doc_ref: str, text: str, confirm: bool = False) -> None:
        if not confirm:
            raise PermissionError("write requires explicit user confirmation (confirm=True)")
        p = self._ref(scope, doc_ref)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def search(self, scope: Scope, query: str) -> list[dict[str, Any]]:
        root, q, hits = self._root(), query.lower(), []
        for f in self._files(scope):
            for n, line in enumerate(self._text(f).splitlines(), 1):
                if q in line.lower():
                    hits.append({"ref": f.relative_to(root).as_posix(), "line": n, "text": line.strip()})
        return hits

    def raw(self, request: dict[str, Any]) -> Any:
        op = request.get("op")
        root = self._root()
        if op == "glob":
            return sorted(f.relative_to(root).as_posix() for f in root.glob(request["pattern"])
                          if f.is_file() and ".git" not in f.relative_to(root).parts)
        if op == "read":
            return self._text(self._resolve(request["path"]))
        if op == "grep":
            rx = re.compile(request["pattern"])
            hits = []
            for f in root.glob(request.get("glob", "**/*")):
                if not f.is_file() or ".git" in f.relative_to(root).parts:
                    continue
                for n, line in enumerate(self._text(f).splitlines(), 1):
                    if rx.search(line):
                        hits.append({"ref": f.relative_to(root).as_posix(), "line": n, "text": line.strip()})
            return hits
        if op == "git":
            args = [str(a) for a in request.get("args", [])]
            if not args or args[0] not in READ_ONLY_GIT:
                raise ValueError(f"git subcommand not allowed in raw (read-only only): {args[:1]}")
            r = self._git(args)
            return {"returncode": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
        raise ValueError(f"unknown raw op {op!r}")
