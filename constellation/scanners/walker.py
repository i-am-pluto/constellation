"""Repo walker: honours .gitignore and size limits, classifies files, builds RepoContext."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from constellation.scanners.base import RepoContext

DEFAULT_MAX_FILE_BYTES = 1_000_000
ALWAYS_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv"}

_EXT_KIND = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".go": "go",
    ".tf": "terraform", ".tfvars": "terraform", ".sql": "sql", ".md": "markdown",
    ".json": "json", ".toml": "toml", ".sh": "shell",
}


@dataclass(frozen=True)
class FileEntry:
    path: str  # posix, relative to root
    size: int
    kind: str  # classification, see classify()


def classify(rel_path: str) -> str:
    p = PurePosixPath(rel_path)
    name = p.name.lower()
    parts = [x.lower() for x in p.parts]
    if name == "dockerfile" or name.startswith("dockerfile.") or name.endswith(".dockerfile"):
        return "dockerfile"
    if re.fullmatch(r"(docker-)?compose(\..+)?\.ya?ml", name):
        return "compose"
    if name in ("kustomization.yaml", "kustomization.yml"):
        return "kustomize"
    if name in ("chart.yaml", "chart.yml") or (
        name.startswith("values") and name.endswith((".yaml", ".yml")) and "charts" in parts
    ):
        return "helm"
    if (".github" in parts and "workflows" in parts) or name in (
        ".gitlab-ci.yml", "jenkinsfile", "azure-pipelines.yml",
    ) or ".circleci" in parts:
        return "ci"
    if name in ("catalog-info.yaml", "catalog-info.yml"):
        return "backstage"
    if p.suffix in (".yaml", ".yml"):
        return "yaml"
    return _EXT_KIND.get(p.suffix, "other")


class GitIgnore:
    """Minimal .gitignore matcher (nested files, negation, anchoring, dir-only, ** globs)."""

    def __init__(self) -> None:
        self._rules: list[tuple[str, re.Pattern[str], bool, bool]] = []  # base, regex, negate, dir_only

    def add_file(self, base: str, text: str) -> None:
        for raw in text.splitlines():
            line = raw.rstrip()
            if not line or line.startswith("#"):
                continue
            negate = line.startswith("!")
            if negate:
                line = line[1:]
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            if not line:
                continue
            anchored = "/" in line
            line = line.lstrip("/")
            self._rules.append((base, self._compile(line, anchored), negate, dir_only))

    @staticmethod
    def _compile(pat: str, anchored: bool) -> re.Pattern[str]:
        out, i = "", 0
        while i < len(pat):
            c = pat[i]
            if pat.startswith("**/", i):
                out += "(?:.*/)?"
                i += 3
                continue
            if pat.startswith("**", i):
                out += ".*"
                i += 2
                continue
            if c == "*":
                out += "[^/]*"
            elif c == "?":
                out += "[^/]"
            elif c == "[":
                j = pat.find("]", i + 1)
                if j == -1:
                    out += re.escape(c)
                else:
                    out += "[" + pat[i + 1:j].replace("\\", "\\\\").replace("!", "^", 1) + "]"
                    i = j
            else:
                out += re.escape(c)
            i += 1
        prefix = "" if anchored else "(?:.*/)?"
        return re.compile(prefix + out + r"\Z")

    def ignored(self, rel: str, is_dir: bool) -> bool:
        result = False
        for base, rx, negate, dir_only in self._rules:
            if dir_only and not is_dir:
                continue
            if base:
                if not rel.startswith(base + "/"):
                    continue
                sub = rel[len(base) + 1:]
            else:
                sub = rel
            if rx.match(sub):
                result = not negate
        return result


def walk_repo(root: Path | str, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> list[FileEntry]:
    """Return regular files (sorted by path) not ignored by .gitignore, within the size limit.
    Symlinks are not followed."""
    root = Path(root)
    ignore = GitIgnore()
    entries: list[FileEntry] = []

    def visit(dir_rel: str) -> None:
        d = root / dir_rel if dir_rel else root
        gi = d / ".gitignore"
        if gi.is_file():
            ignore.add_file(dir_rel, gi.read_text(encoding="utf-8", errors="replace"))
        for name in sorted(os.listdir(d)):
            rel = f"{dir_rel}/{name}" if dir_rel else name
            full = d / name
            if full.is_symlink():
                continue
            if full.is_dir():
                if name in ALWAYS_SKIP_DIRS or ignore.ignored(rel, True):
                    continue
                visit(rel)
            elif full.is_file():
                if ignore.ignored(rel, False):
                    continue
                size = full.stat().st_size
                if size > max_file_bytes:
                    continue
                entries.append(FileEntry(rel, size, classify(rel)))

    visit("")
    return entries


def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def build_repo_context(
    root: Path | str,
    *,
    name: str | None = None,
    repo_id: str | None = None,
    remote_url: str | None = None,
    head_sha: str | None = None,
) -> RepoContext:
    """Build a RepoContext; unspecified remote_url/head_sha are read from git when available.
    Default repo_id is repository:<lowercased name>."""
    root = Path(root).resolve()
    name = name or root.name
    return RepoContext(
        root=root,
        repo_id=repo_id or f"repository:{name.lower()}",
        name=name,
        remote_url=remote_url or _git(root, "remote", "get-url", "origin"),
        head_sha=head_sha or _git(root, "rev-parse", "HEAD"),
    )
