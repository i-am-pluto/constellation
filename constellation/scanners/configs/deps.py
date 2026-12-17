"""Dependency-file scanner (pyproject, requirements, package.json, pom.xml, go.mod).

Emits an Application per package, depends_on edges for packages defined in the same repo, and
low-confidence connector hints from known client libraries.
"""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from constellation.graph.models import EdgeType, NodeType
from constellation.scanners.configs.common import (
    EXPLICIT, HINT, PARSE_ERRORS, WEAK_EXPLICIT, Builder, ConfigScanner, application_for, dir_of, slug,
)
from constellation.scanners.configs.hints import hints_for
from constellation.scanners.walker import walk_repo


@dataclass
class Pkg:
    path: str
    eco: str
    name: str  # application name
    key: str  # ecosystem-level identity used to resolve internal dependencies
    declared: bool  # name came from the file (not guessed from the directory)
    deps: list[str] = field(default_factory=list)  # dependency identities (same space as `key`)
    language: str = ""


def _pep503(s: str) -> str:
    return re.sub(r"[-_.]+", "-", s).lower()


def _req_name(spec: str) -> str | None:
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return _pep503(m.group(1)) if m else None


def _fallback(rel: str, ctx_name: str) -> str:
    d = dir_of(rel)
    return PurePosixPath(d).name if d else ctx_name


def parse_pyproject(rel, text, ctx_name) -> Pkg:
    doc = tomllib.loads(text)
    proj = doc.get("project", {})
    poetry = doc.get("tool", {}).get("poetry", {})
    name = proj.get("name") or poetry.get("name")
    specs = list(proj.get("dependencies", []))
    for group in proj.get("optional-dependencies", {}).values():
        specs += group
    deps = [n for n in map(_req_name, specs) if n]
    deps += [_pep503(k) for k in poetry.get("dependencies", {}) if k.lower() != "python"]
    return Pkg(rel, "python", name or _fallback(rel, ctx_name), _pep503(name) if name else "", bool(name),
               sorted(set(deps)), "python")


def parse_requirements(rel, text, ctx_name) -> Pkg:
    deps = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith(("-", "git+", "http")):
            n = _req_name(line)
            if n:
                deps.append(n)
    return Pkg(rel, "python", _fallback(rel, ctx_name), "", False, sorted(set(deps)), "python")


def parse_package_json(rel, text, ctx_name) -> Pkg:
    doc = json.loads(text)
    if not isinstance(doc, dict):
        raise ValueError("package.json is not an object")
    name = doc.get("name")
    deps = {}
    for sect in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        deps.update(doc.get(sect) or {})
    return Pkg(rel, "npm", name or _fallback(rel, ctx_name), name or "", bool(name), sorted(deps), "javascript")


def parse_pom(rel, text, ctx_name) -> Pkg:
    root = ET.fromstring(text)
    ns = re.match(r"\{.*\}", root.tag)
    p = ns.group(0) if ns else ""

    def child(el, tag):
        c = el.find(f"{p}{tag}")
        return c.text.strip() if c is not None and c.text else None

    artifact = child(root, "artifactId")
    group = child(root, "groupId") or (child(root.find(f"{p}parent"), "groupId") if root.find(f"{p}parent") is not None else None)
    deps = []
    for d in root.iter(f"{p}dependency"):
        g, a = child(d, "groupId"), child(d, "artifactId")
        if g and a:
            deps.append(f"{g}:{a}")
    return Pkg(rel, "maven", artifact or _fallback(rel, ctx_name), f"{group}:{artifact}" if group and artifact else "",
               bool(artifact), sorted(set(deps)), "java")


def parse_gomod(rel, text, ctx_name) -> Pkg:
    module = None
    deps: list[str] = []
    in_block = False
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if line.startswith("module "):
            module = line.split(None, 1)[1].strip('"')
        elif line.startswith("require ("):
            in_block = True
        elif in_block and line == ")":
            in_block = False
        elif in_block and line:
            deps.append(line.split()[0])
        elif line.startswith("require "):
            deps.append(line.split()[1])
    return Pkg(rel, "go", module.rsplit("/", 1)[-1] if module else _fallback(rel, ctx_name), module or "",
               bool(module), sorted(set(deps)), "go")


def _parser_for(rel: str):
    n = PurePosixPath(rel).name
    if n == "pyproject.toml":
        return parse_pyproject
    if re.fullmatch(r"requirements([-_.].+)?\.txt", n):
        return parse_requirements
    return {"package.json": parse_package_json, "pom.xml": parse_pom, "go.mod": parse_gomod}.get(n)


class DependencyScanner(ConfigScanner):
    name = "config-deps"

    @staticmethod
    def matches(rel: str) -> bool:
        return _parser_for(rel) is not None

    def _load(self, ctx, rel) -> Pkg | None:
        text = (Path(ctx.root) / rel).read_text(encoding="utf-8", errors="replace")
        try:
            return _parser_for(rel)(rel, text, ctx.name)
        except PARSE_ERRORS:
            return None

    def scan(self, repo_ctx, changed_files=None):
        # Internal-dependency resolution needs every package name in the repo, so read all dependency
        # files for the name map but only emit facts for the requested ones.
        every = self.candidates(repo_ctx, None)
        wanted = set(every if changed_files is None else changed_files)
        pkgs = {rel: self._load(repo_ctx, rel) for rel in every}
        known: dict[tuple[str, str], Pkg] = {(p.eco, p.key): p for p in pkgs.values() if p and p.declared and p.key}
        b = Builder(self.name)
        for rel, pkg in sorted(pkgs.items()):
            if pkg is None or rel not in wanted:
                continue
            conf = EXPLICIT if pkg.declared else WEAK_EXPLICIT
            app = application_for(b, repo_ctx, pkg.name, {"language": pkg.language, "path": rel, "ecosystem": pkg.eco},
                                  conf)
            for dep in pkg.deps:
                target = known.get((pkg.eco, dep))
                if target is not None and target is not pkg:
                    other = application_for(b, repo_ctx, target.name,
                                            {"language": target.language, "path": target.path, "ecosystem": target.eco}, EXPLICIT)
                    b.edge(EdgeType.DEPENDS_ON, app, other, EXPLICIT)
                for cat, sub, etype in hints_for(dep):
                    b.edge(etype, app, b.connector(cat, sub, HINT), HINT, {"hint": f"dependency:{dep}"})
        return b.result()
