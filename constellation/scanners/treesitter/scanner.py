"""Tree-sitter scanner: code_facts for every supported file; cross-service relationships lifted to edges.

- code_facts kinds: symbol, import, call, route, http_call (keyed to the Repository).
- Lifted edges (confidence 0.8-0.9, source scanner:treesitter):
    * an http_call whose URL matches a route owned by a different application (same repository)
      -> depends_on(client_app -> server_app) and called_by(server_app -> client_app)
    * an import of another application's package (same repository) -> depends_on
- "Application" here is the nearest ancestor directory holding a manifest (package.json, pyproject.toml,
  setup.py, pom.xml, go.mod, build.gradle); a repo with one manifest at its root is a single application.
- Unsupported languages / missing grammars are skipped and recorded in `Scanner.notes`, never an error.
- Incremental: facts of changed files are returned; per-file facts are cached in memory by content hash so
  edge lifting still sees routes of unchanged files without re-parsing them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from constellation.graph.models import CodeFact, Edge, EdgeType, Node, NodeType, scanner_source
from constellation.scanners.base import RepoContext, ScanResult, Scanner
from constellation.scanners.treesitter.extract import EXT_LANG, FileFacts, extract_file, language_available
from constellation.scanners.walker import DEFAULT_MAX_FILE_BYTES, walk_repo

log = logging.getLogger(__name__)

NAME = "treesitter"
SOURCE = scanner_source(NAME)
CONF_FACT = 0.95
CONF_CALL = 0.90
CONF_EDGE_EXACT = 0.90
CONF_EDGE_FUZZY = 0.85
CONF_EDGE_IMPORT = 0.80
MANIFESTS = {"package.json", "pyproject.toml", "setup.py", "pom.xml", "go.mod", "build.gradle"}
_PLACEHOLDER = re.compile(r"\{[^}]*\}|<[^>]*>|:\w+")


def _lang_of(path: str) -> str | None:
    return EXT_LANG.get(PurePosixPath(path).suffix.lower())


def normalize_path(p: str) -> str:
    p = p.split("?", 1)[0].split("#", 1)[0]
    p = _PLACEHOLDER.sub("{}", p)
    p = re.sub(r"/+", "/", p)
    if not p.startswith("/"):
        p = "/" + p
    return p.rstrip("/") or "/"


def split_url(url: str) -> tuple[str | None, str] | None:
    """(host or None, normalized path). None when the URL is not path-like."""
    if re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        u = urlsplit(url.replace("{}", "x"))
        host = (u.hostname or "").lower() or None
        raw = url.split("://", 1)[1]
        path = raw[raw.find("/"):] if "/" in raw else "/"
        return host, normalize_path(path)
    if url.startswith("{}/"):  # leading base-url variable, e.g. `${API}/users`
        url = url[2:]
    if not url.startswith("/"):
        return None
    return None, normalize_path(url)


def _pkg_names(root: Path, app_dir: str, default: str) -> set[str]:
    names = {PurePosixPath(app_dir).name or default}
    base = root / app_dir if app_dir else root
    pj = base / "package.json"
    try:
        if pj.is_file():
            n = json.loads(pj.read_text(encoding="utf-8")).get("name")
            if n:
                names.add(n)
        pp = base / "pyproject.toml"
        if pp.is_file():
            m = re.search(r'^name\s*=\s*"([^"]+)"', pp.read_text(encoding="utf-8"), re.M)
            if m:
                names.add(m.group(1))
    except (OSError, ValueError):
        pass
    return {n.lower().replace("-", "_") for n in names}


class TreeSitterScanner(Scanner):
    name = NAME

    def __init__(self, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> None:
        self._max = max_file_bytes
        self._cache: dict[tuple[str, str], tuple[str, FileFacts]] = {}  # (repo_id, path) -> (hash, facts)
        self.notes: list[str] = []

    def supports(self, repo_ctx: RepoContext) -> bool:
        return any(_lang_of(e.path) for e in walk_repo(repo_ctx.root, self._max))

    # ------------------------------------------------------------------ scan
    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        self.notes = []
        root = Path(repo_ctx.root)
        entries = walk_repo(root, self._max)
        all_paths = {e.path for e in entries}
        app_dirs = sorted({"" if (par := str(PurePosixPath(e.path).parent)) == "." else par
                           for e in entries if PurePosixPath(e.path).name in MANIFESTS})
        changed = None if changed_files is None else {c for c in changed_files}

        # drop cache for files that disappeared
        for key in [k for k in self._cache if k[0] == repo_ctx.repo_id and k[1] not in all_paths]:
            del self._cache[key]

        facts_by_file: dict[str, FileFacts] = {}
        unsupported: dict[str, int] = {}
        for e in entries:
            lang = _lang_of(e.path)
            if lang is None:
                continue
            if not language_available(lang):
                unsupported[lang] = unsupported.get(lang, 0) + 1
                continue
            data = (root / e.path).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            cached = self._cache.get((repo_ctx.repo_id, e.path))
            if cached and cached[0] == digest:
                facts = cached[1]
            else:
                facts = extract_file(lang, data)
                if facts is None:
                    continue
                self._cache[(repo_ctx.repo_id, e.path)] = (digest, facts)
            facts_by_file[e.path] = facts
        for lang, n in sorted(unsupported.items()):
            self.notes.append(f"skipped {n} {lang} file(s): grammar not available")

        # ---- code_facts (changed files only on incremental runs)
        result = ScanResult()
        for path, ff in sorted(facts_by_file.items()):
            if changed is not None and path not in changed:
                continue
            result.code_facts.extend(self._code_facts(repo_ctx, path, ff))

        # ---- lifted cross-service edges (always over the whole repo)
        self._lift(repo_ctx, facts_by_file, app_dirs, result)
        return result

    # ------------------------------------------------------------ code facts
    def _fact(self, repo_ctx: RepoContext, kind: str, key: str, path: str, conf: float, props: dict) -> CodeFact:
        return CodeFact(repo_id=repo_ctx.repo_id, kind=kind, key=key, path=path,
                        confidence=conf, source=SOURCE, props=props)

    def _code_facts(self, ctx: RepoContext, path: str, ff: FileFacts) -> list[CodeFact]:
        lang = _lang_of(path)
        out: list[CodeFact] = []
        for s in ff.symbols:
            out.append(self._fact(ctx, "symbol", f"{path}::{s['qualname']}", path, CONF_FACT,
                                  {"name": s["name"], "qualname": s["qualname"], "symbol_kind": s["symbol_kind"],
                                   "line": s["line"], "language": lang}))
        for i in ff.imports:
            out.append(self._fact(ctx, "import", f"{path}::{i['module']}", path, CONF_FACT,
                                  {"module": i["module"], "line": i["line"], "language": lang}))
        seen: set[tuple[str, str]] = set()
        for c in ff.calls:
            k = (c["caller"], c["callee"])
            if k in seen:
                continue
            seen.add(k)
            out.append(self._fact(ctx, "call", f"{path}::{c['caller']}->{c['callee']}", path, CONF_CALL,
                                  {"caller": c["caller"], "callee": c["callee"], "line": c["line"], "language": lang}))
        for r in ff.routes:
            out.append(self._fact(ctx, "route", f"{r['method']} {r['route']}::{path}", path, CONF_FACT,
                                  {"method": r["method"], "route": r["route"], "handler": r["handler"],
                                   "line": r["line"], "language": lang}))
        for h in ff.http_calls:
            out.append(self._fact(ctx, "http_call", f"{h['method']} {h['url']}::{path}:{h['line']}", path, CONF_FACT,
                                  {"method": h["method"], "url": h["url"], "caller": h["caller"],
                                   "line": h["line"], "language": lang}))
        return out

    # --------------------------------------------------------------- lifting
    def _lift(self, ctx: RepoContext, facts: dict[str, FileFacts], app_dirs: list[str], result: ScanResult) -> None:
        if len(app_dirs) < 2:
            return  # a single application cannot depend on itself
        root = Path(ctx.root)

        def app_dir_of(path: str) -> str | None:
            best = None
            for d in app_dirs:
                if d == "" or path.startswith(d + "/"):
                    if best is None or len(d) > len(best):
                        best = d
            return best

        def app_id(d: str) -> str:
            return f"application:{(PurePosixPath(d).name if d else ctx.name).lower()}"

        names = {d: _pkg_names(root, d, ctx.name) for d in app_dirs}
        host_to_dir = {PurePosixPath(d).name.lower() if d else ctx.name.lower(): d for d in app_dirs}

        routes: list[tuple[str, str, str]] = []  # (app_dir, method, normalized route)
        for path, ff in facts.items():
            d = app_dir_of(path)
            if d is None:
                continue
            routes.extend((d, r["method"], normalize_path(r["route"])) for r in ff.routes)

        lifted: dict[tuple[str, str], tuple[float, str]] = {}  # (client_dir, server_dir) -> (conf, why)

        def note(src: str, dst: str, conf: float, why: str) -> None:
            if src != dst and lifted.get((src, dst), (0.0, ""))[0] < conf:
                lifted[(src, dst)] = (conf, why)

        for path, ff in sorted(facts.items()):
            cdir = app_dir_of(path)
            if cdir is None:
                continue
            for h in ff.http_calls:
                parsed = split_url(h["url"])
                if parsed is None:
                    continue
                host, upath = parsed
                host_dir = None
                if host is not None and host not in ("localhost", "127.0.0.1"):
                    host_dir = host_to_dir.get(host.split(":")[0])
                    if host_dir is None:
                        continue  # external host, not a service of this repository
                for sdir, method, rpath in routes:
                    if sdir == cdir or (host_dir is not None and sdir != host_dir):
                        continue
                    if method not in ("ANY", h["method"]):
                        continue
                    if upath == rpath:
                        note(cdir, sdir, CONF_EDGE_EXACT, f"{h['method']} {upath} ({path}:{h['line']})")
                    elif rpath != "/" and upath.endswith(rpath):
                        note(cdir, sdir, CONF_EDGE_FUZZY, f"{h['method']} {upath} ~ {rpath} ({path}:{h['line']})")
            for imp in ff.imports:
                mod = imp["module"]
                if mod.startswith("."):
                    continue
                top = re.split(r"[./]", mod.lstrip("@"), 1)[0].lower().replace("-", "_")
                full = mod.lower().replace("-", "_")
                for d, ns in names.items():
                    if d != cdir and (top in ns or full in ns):
                        note(cdir, d, CONF_EDGE_IMPORT, f"import {mod} ({path}:{imp['line']})")

        node_dirs: dict[str, str] = {}
        for (c, s), (conf, why) in sorted(lifted.items()):
            for d in (c, s):
                node_dirs[app_id(d)] = d
            result.edges.append(Edge(type=EdgeType.DEPENDS_ON, src=app_id(c), dst=app_id(s), confidence=conf,
                                     source=SOURCE, props={"via": why}))
            if "import " not in why:
                result.edges.append(Edge(type=EdgeType.CALLED_BY, src=app_id(s), dst=app_id(c), confidence=conf,
                                         source=SOURCE, props={"via": why}))
        for nid, d in sorted(node_dirs.items()):
            result.nodes.append(Node(id=nid, type=NodeType.APPLICATION, name=nid.split(":", 1)[1],
                                     confidence=CONF_FACT, source=SOURCE,
                                     props={"root": d or ".", "repo_id": ctx.repo_id}))


SCANNER = TreeSitterScanner
