"""Docs and ownership scanner: markdown docs -> Document nodes, CODEOWNERS/prose -> Party + owned_by.

Deterministic. Document and CODEOWNERS facts use confidence 0.95/0.90; prose ownership mentions 0.5.
People are stored by first name (or company-email local part / handle as key); non-company emails
are dropped. Stale candidates are recorded as Document props only (data, no flagging).
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from constellation.config import org_email_domains
from constellation.graph.models import Edge, EdgeType, Node, NodeType, scanner_source
from constellation.scanners.base import RepoContext, ScanResult, Scanner
from constellation.scanners.walker import walk_repo

NAME = "docs"
SOURCE = scanner_source(NAME)
CONF_DOC = 0.95
CONF_CODEOWNERS = 0.90
CONF_PROSE = 0.5

CODEOWNERS_PATHS = ("CODEOWNERS", ".github/CODEOWNERS", ".gitlab/CODEOWNERS", "docs/CODEOWNERS")
APP_CONTAINERS = {"services", "apps", "packages", "cmd", "libs", "modules", "projects"}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TEAM_HANDLE = re.compile(r"(?<![\w@/])@([\w.-]+)/([\w.-]+)")
_TEAM_PHRASE = re.compile(r"\b([A-Z][\w&-]*(?: [A-Z][\w&-]*){0,3}) [Tt]eam\b")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_OWNER_HEADING = re.compile(r"^(owners?|ownership|owned by|maintainers?|contacts?|points? of contact)\b", re.I)
_OWNER_LINE = re.compile(r"^\s*[-*]?\s*\**(owners?|owned by|maintainers?)\**\s*[:\-]\s*(.+)$", re.I)
_TEAM_LINE = re.compile(r"^\s*[-*]?\s*\**(?:owning )?team\**\s*:\s*(.+)$", re.I)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ parties

class _Parties:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}

    def team(self, raw: str, confidence: float) -> str | None:
        slug = re.sub(r"-team$", "", _slug(raw))
        if not slug:
            return None
        return self._add(f"party:team:{slug}", slug.replace("-", " ").title(), "team", confidence)

    def person(self, key: str, confidence: float) -> str | None:
        key = key.lower()
        first = re.split(r"[._-]", key)[0]
        if not first:
            return None
        return self._add(f"party:person:{_slug(key)}", first.title(), "person", confidence)

    def _add(self, nid: str, name: str, kind: str, confidence: float) -> str:
        cur = self.nodes.get(nid)
        if cur is None or confidence > cur.confidence:
            self.nodes[nid] = Node(id=nid, type=NodeType.PARTY, name=name, props={"kind": kind},
                                   confidence=confidence, source=SOURCE)
        return nid

    def from_token(self, tok: str, confidence: float) -> list[str]:
        """Party ids for an owner token (email, @org/team, @handle). Non-company emails are dropped."""
        if "@" in tok and not tok.startswith("@"):
            local, _, domain = tok.partition("@")
            org = org_email_domains()
            if org and domain.lower() not in org:  # an outside address is not an owner
                return []
            pid = self.person(local, confidence)
        else:
            m = _TEAM_HANDLE.fullmatch(tok)
            pid = self.team(m.group(2), confidence) if m else self.person(tok.lstrip("@"), confidence)
        return [pid] if pid else []

    def from_text(self, text: str, confidence: float) -> list[str]:
        out: list[str] = []
        for email in _EMAIL.findall(text):
            out += self.from_token(email, confidence)
        rest = _EMAIL.sub(" ", text)
        for m in _TEAM_HANDLE.finditer(rest):
            out += self.from_token(m.group(0), confidence)
        rest = _TEAM_HANDLE.sub(" ", rest)
        for m in re.finditer(r"(?<![\w@/.])@([A-Za-z0-9][\w-]*)", rest):
            out += self.from_token(m.group(0), confidence)
        for m in _TEAM_PHRASE.finditer(rest):
            pid = self.team(m.group(1), confidence)
            if pid:
                out.append(pid)
        return list(dict.fromkeys(out))


# ------------------------------------------------------------------ docs

def classify_doc(path: str, title: str) -> str | None:
    p = PurePosixPath(path)
    name = p.stem.lower()
    parts = [x.lower() for x in p.parts[:-1]]
    if name.startswith("readme"):
        return "readme"
    if name in ("agents", "claude") and not parts:  # the repository's guide for coding agents
        return "agent-guide"
    if any(x in ("adr", "adrs", "decisions") or x.startswith("adr") for x in parts) or re.match(r"adr[-_ ]?\d", name):
        return "adr"
    if any(x in ("runbook", "runbooks", "playbooks", "oncall") for x in parts) or "runbook" in name or "playbook" in name:
        return "runbook"
    if any(x in ("architecture", "design") for x in parts) or any(k in name for k in ("architecture", "design")):
        return "architecture"
    t = title.lower()
    if "runbook" in t or "playbook" in t:
        return "runbook"
    if "architecture" in t:
        return "architecture"
    if re.match(r"(adr[-\s]?\d+|decision record)", t):
        return "adr"
    return None


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str | None, list[str]]:
    """Return (title, front-matter date or None, body lines without code fences)."""
    meta: dict[str, str] = {}
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                for ln in lines[1:i]:
                    k, sep, v = ln.partition(":")
                    if sep:
                        meta[k.strip().lower()] = v.strip().strip("\"'")
                lines = lines[i + 1:]
                break
    body: list[str] = []
    fenced = False
    for ln in lines:
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced:
            body.append(ln)
    title = meta.get("title") or ""
    if not title:
        for ln in body:
            m = _HEADING.match(ln)
            if m and len(m.group(1)) == 1:
                title = m.group(2)
                break
    date = meta.get("last_updated") or meta.get("updated") or meta.get("date")
    return title or fallback_title, date, body


def prose_owners(body: list[str], parties: _Parties) -> list[str]:
    """Owner party ids mentioned in prose (OWNERS-style headings and Owner:/Team: lines)."""
    found: list[str] = []
    in_section = False
    for ln in body:
        h = _HEADING.match(ln)
        if h:
            in_section = bool(_OWNER_HEADING.match(h.group(2).strip().strip("*")))
            continue
        m = _OWNER_LINE.match(ln)
        t = _TEAM_LINE.match(ln)
        if m:
            found += parties.from_text(m.group(2), CONF_PROSE)
        elif t:
            val = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t.group(1)).strip(" *_`")
            toks = parties.from_text(val, CONF_PROSE)
            if toks:
                found += toks
            elif val and len(val.split()) <= 4:
                pid = parties.team(val, CONF_PROSE)
                if pid:
                    found.append(pid)
        elif in_section:
            found += parties.from_text(ln, CONF_PROSE)
    return list(dict.fromkeys(found))


def subject_of(path: str, repo_ctx: RepoContext) -> tuple[str, str]:
    """(subject node id, covered directory). Docs under services/<x>/ etc. document application:<x>."""
    parts = PurePosixPath(path).parts
    if len(parts) >= 3 and parts[0].lower() in APP_CONTAINERS:
        return f"application:{parts[1].lower()}", "/".join(parts[:2])
    d = str(PurePosixPath(path).parent)
    return repo_ctx.repo_id, "" if d == "." else d


# ------------------------------------------------------------------ dates

def _git_date(root: Path, *args: str) -> datetime | None:
    if not (root / ".git").exists():
        return None
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI", *args],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    s = out.stdout.strip()
    return datetime.fromisoformat(s) if out.returncode == 0 and s else None


def _parse_date(s: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


# ------------------------------------------------------------------ scanner

class DocsScanner(Scanner):
    name = NAME

    def supports(self, repo_ctx: RepoContext) -> bool:
        root = Path(repo_ctx.root)
        if any((root / p).is_file() for p in CODEOWNERS_PATHS):
            return True
        return any(e.kind == "markdown" for e in walk_repo(root))

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        root = Path(repo_ctx.root)
        entries = walk_repo(root)
        all_paths = [e.path for e in entries]
        md_paths = [e.path for e in entries if e.kind == "markdown"]
        code_paths = [p for p in all_paths if p not in set(md_paths)]

        if changed_files is None:
            doc_targets = md_paths
            do_codeowners = True
        else:
            changed = set(changed_files)
            changed_code = [p for p in changed if p not in set(md_paths) and p in set(all_paths)]
            doc_targets = [
                p for p in md_paths
                if p in changed or any(self._covers(subject_of(p, repo_ctx)[1], c) for c in changed_code)
            ]
            do_codeowners = any(p in changed for p in CODEOWNERS_PATHS)
            if do_codeowners:  # owner edges target documents, so re-evaluate all of them
                doc_targets = md_paths

        parties = _Parties()
        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}
        now = datetime.now(timezone.utc)

        def add_edge(type_: EdgeType, src: str, dst: str, conf: float, props: dict | None = None) -> None:
            e = Edge(type=type_, src=src, dst=dst, confidence=conf, source=SOURCE, props=props or {})
            cur = edges.get(e.id)
            if cur is None or conf > cur.confidence:
                edges[e.id] = e

        doc_ids: dict[str, str] = {}
        for path in doc_targets:
            doc_ids[path] = f"document:{repo_ctx.repo_id.split(':', 1)[1]}/{path}"

        for path in doc_targets:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
            title, fm_date, body = parse_markdown(text, PurePosixPath(path).stem)
            kind = classify_doc(path, title)
            if kind is None:
                del doc_ids[path]
                continue
            subject, covers = subject_of(path, repo_ctx)
            updated = (_parse_date(fm_date) if fm_date else None) or _git_date(root, "--", path) \
                or _mtime(root / path)
            code_changed = self._code_changed(root, covers, code_paths)
            props = {"path": path, "title": title, "kind": kind, "last_updated": _iso(updated),
                     "covers": covers or "."}
            if code_changed is not None:
                days = (code_changed - updated).days
                props.update(code_last_changed=_iso(code_changed), stale_candidate=days > 0,
                             stale_days=max(days, 0))
            else:
                props.update(code_last_changed=None, stale_candidate=False, stale_days=0)
            doc_id = doc_ids[path]
            nodes[doc_id] = Node(id=doc_id, type=NodeType.DOCUMENT, name=title, props=props,
                                 confidence=CONF_DOC, source=SOURCE, last_verified_at=now)
            add_edge(EdgeType.DOCUMENTED_IN, subject, doc_id, CONF_DOC)
            for pid in prose_owners(body, parties):
                add_edge(EdgeType.OWNED_BY, subject, pid, CONF_PROSE, {"via": "prose", "doc": path})

        if do_codeowners:
            self._codeowners(root, repo_ctx, md_paths, doc_ids, nodes, parties, add_edge)

        nodes.update({k: v for k, v in parties.nodes.items()})
        return ScanResult(nodes=list(nodes.values()), edges=list(edges.values()))

    @staticmethod
    def _covers(covers: str, path: str) -> bool:
        return covers == "" or path == covers or path.startswith(covers + "/")

    @staticmethod
    def _code_changed(root: Path, covers: str, code_paths: list[str]) -> datetime | None:
        under = [p for p in code_paths if DocsScanner._covers(covers, p)]
        if not under:
            return None
        g = _git_date(root, "--", covers or ".", ":(exclude,glob)**/*.md")
        if g is not None:
            return g
        return max(_mtime(root / p) for p in under)

    def _codeowners(self, root, repo_ctx, md_paths, doc_ids, nodes, parties, add_edge) -> None:
        for rel in CODEOWNERS_PATHS:
            f = root / rel
            if not f.is_file():
                continue
            for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.split(" #")[0].strip()
                if not line or line.startswith("#") or re.match(r"^\^?\[.*\]", line):
                    continue
                pattern, *owners = line.split()
                pids: list[str] = []
                for tok in owners:
                    pids += parties.from_token(tok, CONF_CODEOWNERS)
                if not pids:
                    continue
                for src in self._owned_subjects(pattern, repo_ctx, md_paths, doc_ids):
                    for pid in pids:
                        add_edge(EdgeType.OWNED_BY, src, pid, CONF_CODEOWNERS,
                                 {"via": "codeowners", "file": rel, "pattern": pattern})
            break

    @staticmethod
    def _owned_subjects(pattern: str, repo_ctx: RepoContext, md_paths: list[str], doc_ids: dict[str, str]) -> list[str]:
        if pattern == "*":
            return [repo_ctx.repo_id]
        pat = pattern.lstrip("/")
        out: list[str] = []
        parts = PurePosixPath(pat.rstrip("/")).parts
        if len(parts) == 2 and parts[0].lower() in APP_CONTAINERS and "*" not in parts[1]:
            out.append(f"application:{parts[1].lower()}")
        if pat.endswith(".md") or "docs" in pat or "*" in pat:
            base = pat.rstrip("/")
            for p in md_paths:
                if p in doc_ids and (fnmatch.fnmatch(p, base) or fnmatch.fnmatch(p, base + "/*")
                                     or (pat.endswith("/") and p.startswith(pat))
                                     or ("/" not in pat and fnmatch.fnmatch(PurePosixPath(p).name, pat))):
                    out.append(doc_ids[p])
        return list(dict.fromkeys(out))


SCANNER = DocsScanner
