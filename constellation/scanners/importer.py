"""ScanResult -> graph importer (T36), with a reconcile step for Application ids.

Application id convention
-------------------------
Scanners derive Application ids independently, so the same service shows up under several ids:
  tree-sitter   application:<dirname.lower()>            e.g. application:payments_api
  configs       application:<slug(name)>                 e.g. application:payments-api (keeps `_` and `.`)
  docs          application:<dir.lower()>                e.g. application:Payments-API -> application:payments-api
  backstage     application:<name> | application:<kind>/<name>   (api/..., resource/...)
  manifests     application:<app label/name>

Before upsert, every `application:` id (nodes, and edge endpoints) is reconciled:
  1. canonical slug: lowercase, every run of non-alphanumerics becomes '-', edges trimmed
     (`Payments_API` -> `payments-api`, `api/payments` -> `api-payments`).
  2. alias table: slug -> canonical slug. Sources, in increasing precedence: aliases found in the graph
     (application nodes' props.aliases), aliases declared by nodes in this batch (props.aliases), and the
     explicit `aliases` argument. Keys and values may be bare names or full `application:` ids; both are
     slugged. This is how `application:api/payments` is folded into `application:payments`.
  3. nodes that collapse to one canonical id are merged: highest confidence wins the name/source/props
     (lower ones fill gaps), and every other raw id (plus declared aliases) is recorded, sorted, in
     props.aliases. A higher-confidence name already in the graph is kept. Edges are remapped and
     de-duplicated (highest confidence wins); self-loops produced by a merge are dropped.

Incremental semantics: facts are upserted through GraphService (merge policy: locked/user facts and
tombstones are never overridden or resurrected, lower rank never overwrites higher). Re-seen facts get
last_verified_at refreshed. Code facts of this scanner that live in deleted files, or in changed files but
were not re-emitted, are not removable through GraphService (no delete API), so they are marked stale
(props.stale=True, confidence halved) for re-verification; a later re-seen fact clears the mark.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from constellation.graph.models import CodeFact, Edge, Node, NodeType, source_rank
from constellation.graph.service import GraphService, GraphValidationError
from constellation.scanners.base import ScanResult

APP_PREFIX = "application:"
STALE_FACTOR = 0.5
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def canonical_slug(text: str) -> str:
    """Lowercase, non-alphanumerics to '-', trimmed. Accepts a bare name or an `application:` id."""
    if text.lower().startswith(APP_PREFIX):
        text = text[len(APP_PREFIX):]
    return _NON_ALNUM.sub("-", text.lower()).strip("-") or "root"


def _declared_aliases(node: Node) -> list[str]:
    raw = node.props.get("aliases") or []
    return [str(a) for a in raw] if isinstance(raw, (list, tuple, set)) else []


def build_alias_table(*, graph_nodes: Sequence[Node] = (), batch_nodes: Sequence[Node] = (),
                      explicit: Mapping[str, str] | None = None) -> dict[str, str]:
    """alias slug -> canonical slug. Later sources override earlier ones."""
    table: dict[str, str] = {}
    for n in (*graph_nodes, *batch_nodes):
        if n.type != NodeType.APPLICATION:
            continue
        target = canonical_slug(n.id)
        for a in _declared_aliases(n):
            if canonical_slug(a) != target:
                table[canonical_slug(a)] = target
    for a, t in (explicit or {}).items():
        table[canonical_slug(a)] = canonical_slug(t)
    return table


def canonical_app_id(node_id: str, alias_table: Mapping[str, str]) -> str:
    """Canonical `application:<slug>` for any application id; other ids are returned unchanged."""
    if not node_id.startswith(APP_PREFIX):
        return node_id
    slug = canonical_slug(node_id)
    for _ in range(5):  # follow alias chains, bounded to survive cycles
        nxt = alias_table.get(slug)
        if nxt is None or nxt == slug:
            break
        slug = nxt
    return APP_PREFIX + slug


def _rank_key(n: Node) -> tuple[float, int]:
    return (n.confidence, source_rank(n.source))


def reconcile(result: ScanResult, *, alias_table: Mapping[str, str],
              existing: Mapping[str, Node] | None = None) -> tuple[ScanResult, dict[str, str]]:
    """Return (reconciled result, raw id -> canonical id for ids that changed). Pure function."""
    existing = existing or {}
    groups: dict[str, list[Node]] = {}
    others: list[Node] = []
    renames: dict[str, str] = {}
    for n in result.nodes:
        if n.type != NodeType.APPLICATION:
            others.append(n)
            continue
        cid = canonical_app_id(n.id, alias_table)
        groups.setdefault(cid, []).append(n)
        if cid != n.id:
            renames[n.id] = cid

    merged: list[Node] = []
    for cid, members in sorted(groups.items()):
        members = sorted(members, key=lambda n: (_rank_key(n), n.id == cid, n.id), reverse=True)
        best = members[0]
        props: dict[str, Any] = {}
        for m in reversed(members):  # lowest first so the best node's props win
            props.update(m.props)
        aliases: set[str] = set()
        for m in members:
            aliases.update(_declared_aliases(m))
            aliases.add(m.id)
        prev = existing.get(cid)
        name, confidence = best.name, max(m.confidence for m in members)
        if prev is not None:
            aliases.update(_declared_aliases(prev))
            if prev.confidence > best.confidence:
                name = prev.name
        aliases.discard(cid)
        if aliases:
            props["aliases"] = sorted(aliases)
        merged.append(best.model_copy(update={"id": cid, "name": name, "props": props,
                                              "confidence": confidence}))

    def remap(eid: str) -> str:
        return canonical_app_id(eid, alias_table)

    edges: dict[str, Edge] = {}
    for e in result.edges:
        src, dst = remap(e.src), remap(e.dst)
        if src == dst and (src != e.src or dst != e.dst):
            continue  # self-loop created by a merge
        ne = Edge(**{**e.model_dump(exclude={"id"}), "src": src, "dst": dst}) if (src, dst) != (e.src, e.dst) else e
        old = edges.get(ne.id)
        if old is None or ne.confidence > old.confidence:
            edges[ne.id] = ne
    return (ScanResult(nodes=[*others, *merged], edges=list(edges.values()), code_facts=result.code_facts),
            renames)


@dataclass
class ImportStats:
    nodes: int = 0
    edges: int = 0
    code_facts: int = 0
    stale_facts: int = 0
    renamed_ids: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _repo_id(repo: Any) -> str:
    return repo if isinstance(repo, str) else repo.repo_id


def import_scan(repo: Any, scanner_name: str, result: ScanResult, changed_files: Sequence[str] | None,
                deleted_files: Sequence[str] = (), *, svc: GraphService,
                aliases: Mapping[str, str] | None = None) -> ImportStats:
    """Import `result` through `svc`. `repo` is a RepoContext or a repository node id.
    changed_files=None means a full scan (all of this scanner's code facts are in scope)."""
    repo_id = _repo_id(repo)
    actor = f"scanner:{scanner_name}"
    now = datetime.now(timezone.utc)
    stats = ImportStats()

    app_nodes = svc.list_nodes(type=NodeType.APPLICATION, limit=100000)
    table = build_alias_table(graph_nodes=app_nodes, batch_nodes=result.nodes, explicit=aliases)
    rec, stats.renamed_ids = reconcile(result, alias_table=table, existing={n.id: n for n in app_nodes})

    for n in rec.nodes:
        svc.upsert_node(n.model_copy(update={"last_verified_at": now}), actor=actor)
        stats.nodes += 1
    for e in rec.edges:
        try:
            svc.upsert_edge(e.model_copy(update={"last_verified_at": now}), actor=actor)
            stats.edges += 1
        except GraphValidationError as exc:
            stats.errors.append(str(exc))

    if svc.get_node(repo_id) is None:
        if rec.code_facts:
            stats.errors.append(f"code facts skipped: repository {repo_id!r} does not exist")
        return stats

    prior = {(f.kind, f.key): f for f in svc.store.list_code_facts(repo_id)}  # read-only listing
    seen = {(f.kind, f.key) for f in rec.code_facts}
    facts: list[CodeFact] = []
    for f in rec.code_facts:
        props = {**f.props, "stale": False} if prior.get((f.kind, f.key), f).props.get("stale") else f.props
        facts.append(f.model_copy(update={"props": props, "last_verified_at": now}))

    scope = None if changed_files is None else set(changed_files) | set(deleted_files)
    for (kind, key), p in prior.items():
        if (kind, key) in seen or p.props.get("stale") or not p.source.startswith(actor):
            continue
        if scope is not None and p.path not in scope:
            continue
        facts.append(p.model_copy(update={"props": {**p.props, "stale": True},
                                          "confidence": round(p.confidence * STALE_FACTOR, 4)}))
        stats.stale_facts += 1
    try:
        stats.code_facts = svc.upsert_code_facts(facts, actor=actor) - stats.stale_facts
    except GraphValidationError as exc:
        stats.errors.append(str(exc))
    return stats
