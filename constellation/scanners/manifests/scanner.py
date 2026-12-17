"""Deterministic scanner: k8s YAML, Helm charts and Kustomize overlays -> Application / Deployment /
Connector nodes and deployed_as (+ typed connector) edges. Scope (namespace, labels, env var) goes on
edges, never on Connector nodes."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from constellation.graph.models import Edge, EdgeType, Node, NodeType, scanner_source
from constellation.scanners.base import RepoContext, ScanResult, Scanner
from constellation.scanners.manifests import resources as R
from constellation.scanners.walker import walk_repo

WORKLOADS = {"Deployment", "StatefulSet", "CronJob"}
APP_CONF = 0.90
CONNECTOR_CONF = 0.60

_HOSTLIKE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$")
_VAR_HINT = re.compile(r"(URL|URI|HOST|ENDPOINT|ADDR|SERVER|DSN)", re.I)
_LOCAL_SUFFIXES = (".svc", ".cluster.local", ".local", ".localhost")

# (category, tokens). Generic words only; subtype is never guessed.
_CATEGORY_TOKENS: tuple[tuple[str, frozenset[str]], ...] = (
    ("logs_search", frozenset({"log", "logs", "logging", "search"})),
    ("alerting", frozenset({"alert", "alerts", "alerting", "oncall", "pager"})),
    ("communication", frozenset({"chat", "notify", "notification", "notifications", "smtp"})),
    ("task_tracking", frozenset({"tracker", "tickets", "issues"})),
    ("cost_observability", frozenset({"cost", "costs", "billing"})),
    ("kubernetes_observability", frozenset({"k8s", "kube", "kubernetes"})),
    ("source_control", frozenset({"git", "scm"})),
    ("knowledge_docs", frozenset({"wiki", "docs"})),
)
_CATEGORY_EDGE = {
    "logs_search": EdgeType.LOGS_IN,
    "alerting": EdgeType.ALERTS_TO,
    "communication": EdgeType.NOTIFIES_VIA,
    "task_tracking": EdgeType.TRACKED_IN,
    "cost_observability": EdgeType.COSTS_IN,
    "kubernetes_observability": EdgeType.OBSERVED_IN,
    "knowledge_docs": EdgeType.DOCUMENTED_IN,
}


def category_hint(var_name: str, host: str) -> str | None:
    tokens = set(re.split(r"[^a-z0-9]+", f"{var_name} {host}".lower()))
    for cat, words in _CATEGORY_TOKENS:
        if tokens & words:
            return cat
    return None


def external_host(value: Any, var_name: str) -> str | None:
    """Host of an external endpoint referenced by an env var value; only the hostname is kept."""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if "://" in v:
        try:
            host = urlsplit(v).hostname
        except ValueError:
            return None
    elif _VAR_HINT.search(var_name):
        host = v.split("/", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0].lower()
    else:
        return None
    if not host or not _HOSTLIKE.match(host) or host.endswith(_LOCAL_SUFFIXES):
        return None
    return host


def _pod_template(res: dict[str, Any]) -> dict[str, Any]:
    spec = res.get("spec") or {}
    if res.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec")) or {}
    t = spec.get("template")
    return t if isinstance(t, dict) else {}


def _selector_match(selector: dict[str, Any], labels: dict[str, Any]) -> bool:
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())


class ManifestScanner(Scanner):
    name = "k8s-manifests"

    def __init__(self, helm_runner: R.HelmRunner | None = None) -> None:
        self._helm_runner = helm_runner

    # ------------------------------------------------------------ discovery
    def supports(self, repo_ctx: RepoContext) -> bool:
        for e in walk_repo(repo_ctx.root):
            if e.kind in ("kustomize",) or posixpath.basename(e.path).lower() in ("chart.yaml", "chart.yml"):
                return True
            if e.kind in ("yaml", "helm") and R.plain_unit(repo_ctx.root, e.path):
                return True
        return False

    def _units(self, ctx: RepoContext, changed: set[str] | None) -> list[R.Unit]:
        root = ctx.root
        entries = walk_repo(root)
        paths = [e.path for e in entries]
        units: list[R.Unit] = []
        consumed: set[str] = set()

        chart_dirs = sorted(
            posixpath.dirname(p) for p in paths if posixpath.basename(p).lower() in ("chart.yaml", "chart.yml")
        )
        for cd in chart_dirs:
            under = [p for p in paths if (p.startswith(cd + "/") if cd else True)]
            consumed.update(under)
            if changed is None or changed & set(under):
                units += R.helm_units(root, cd, under, self._helm_runner)

        kdirs = sorted(
            posixpath.dirname(e.path) for e in entries
            if e.kind == "kustomize" and not any(e.path.startswith(c + "/") for c in chart_dirs if c)
        )
        referenced = {t for d in kdirs for t in R.kustomize_refs(root, d)}
        for kd in kdirs:
            if kd in referenced:
                files: set[str] = set()
                R.load_kustomization(root, kd, files)  # mark base files consumed
                consumed |= files
                continue
            u = R.kustomize_unit(root, kd)
            if u:
                consumed |= u.files
                if changed is None or changed & u.files:
                    units.append(u)
        for e in entries:
            if e.kind in ("yaml", "helm") and e.path not in consumed and (changed is None or e.path in changed):
                u = R.plain_unit(root, e.path)
                if u:
                    units.append(u)
        return units

    # ------------------------------------------------------------ scan
    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        changed = None if changed_files is None else {c.replace("\\", "/") for c in changed_files}
        src = scanner_source(self.name)
        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}

        def put_node(n: Node) -> None:
            old = nodes.get(n.id)
            if old is None or n.confidence > old.confidence:
                if old:
                    n.props = {**old.props, **n.props}
                nodes[n.id] = n

        def put_edge(e: Edge) -> None:
            old = edges.get(e.id)
            if old is None or e.confidence > old.confidence:
                edges[e.id] = e

        for unit in self._units(repo_ctx, changed):
            self._emit_unit(repo_ctx, unit, src, put_node, put_edge)

        return ScanResult(
            nodes=[nodes[k] for k in sorted(nodes)],
            edges=[edges[k] for k in sorted(edges)],
        )

    def _emit_unit(self, ctx: RepoContext, unit: R.Unit, src: str, put_node, put_edge) -> None:
        res = unit.resources
        services = [r for r in res if r.get("kind") == "Service"]
        ingresses = [r for r in res if r.get("kind") == "Ingress"]
        conf = unit.confidence
        keys_seen: dict[str, int] = {}
        planned: list[tuple[dict[str, Any], str, str]] = []
        for w in res:
            if w.get("kind") not in WORKLOADS:
                continue
            tmpl = _pod_template(w)
            labels = {**((w.get("metadata") or {}).get("labels") or {}),
                      **((tmpl.get("metadata") or {}).get("labels") or {})}
            wname = str((w.get("metadata") or {}).get("name", ""))
            app = str(labels.get("app.kubernetes.io/name") or labels.get("app") or wname).lower()
            if not app:
                continue
            comp = labels.get("app.kubernetes.io/component")
            key = f"{app}/{str(comp).lower()}@{unit.env}" if comp else f"{app}@{unit.env}"
            keys_seen[key] = keys_seen.get(key, 0) + 1
            planned.append((w, app, key))

        for w, app, key in planned:
            meta = w.get("metadata") or {}
            wname = str(meta.get("name", ""))
            if keys_seen[key] > 1:
                key = f"{key.rsplit('@', 1)[0]}/{wname.lower()}@{unit.env}"
            tmpl = _pod_template(w)
            labels = {**(meta.get("labels") or {}), **((tmpl.get("metadata") or {}).get("labels") or {})}
            ns = meta.get("namespace")
            pod = tmpl.get("spec") or {}
            containers = (pod.get("containers") or [])
            images = sorted({str(c.get("image")) for c in containers if c.get("image")})
            svc = [s for s in services if _selector_match(((s.get("spec") or {}).get("selector")) or {}, labels)]
            svc_names = {(s.get("metadata") or {}).get("name") for s in svc}
            hosts: set[str] = set()
            for ing in ingresses:
                for rule in (ing.get("spec") or {}).get("rules") or []:
                    for path in ((rule.get("http") or {}).get("paths") or []):
                        b = ((path.get("backend") or {}).get("service") or {}).get("name")
                        if b in svc_names and rule.get("host"):
                            hosts.add(str(rule["host"]))
            dep_id = f"deployment:{key}"
            app_id = f"application:{app}"
            props: dict[str, Any] = {
                "env": unit.env, "workload_kind": w["kind"], "workload_name": wname,
                "namespace": ns, "images": images, "render": unit.kind, "manifest_path": unit.ref,
            }
            rep = (w.get("spec") or {}).get("replicas")
            if isinstance(rep, int):
                props["replicas"] = rep
            if svc:
                props["services"] = sorted(
                    ({"name": (s.get("metadata") or {}).get("name"),
                      "ports": sorted({p.get("port") for p in (s.get("spec") or {}).get("ports") or []
                                       if isinstance(p.get("port"), int)})} for s in svc),
                    key=lambda d: str(d["name"]),
                )
            if hosts:
                props["ingress_hosts"] = sorted(hosts)
            put_node(Node(id=app_id, type=NodeType.APPLICATION, name=app, confidence=min(conf, APP_CONF), source=src))
            put_node(Node(id=dep_id, type=NodeType.DEPLOYMENT, name=key, props=props, confidence=conf, source=src))
            put_edge(Edge(type=EdgeType.DEPLOYED_AS, src=app_id, dst=dep_id, confidence=conf, source=src,
                          props={"namespace": ns, "env": unit.env, "workload_kind": w["kind"],
                                 "labels": dict(sorted(labels.items()))}))
            if ctx.repo_id:
                put_edge(Edge(type=EdgeType.CONTAINS, src=ctx.repo_id, dst=app_id,
                              confidence=min(conf, APP_CONF), source=src))
            self._emit_connectors(unit, containers, app_id, ns, src, put_node, put_edge)

    def _emit_connectors(self, unit, containers, app_id, ns, src, put_node, put_edge) -> None:
        for c in containers:
            for ev in c.get("env") or []:
                var = ev.get("name") if isinstance(ev, dict) else None
                host = external_host(ev.get("value"), var or "") if var else None
                if not host:
                    continue
                cat = category_hint(var, host)
                cid = f"connector:{host}"
                props: dict[str, Any] = {"endpoint_ref": var}
                if cat:
                    props["category_hint"] = cat
                conf = min(CONNECTOR_CONF, unit.confidence)
                put_node(Node(id=cid, type=NodeType.CONNECTOR, name=host, props=props, confidence=conf, source=src))
                et = _CATEGORY_EDGE.get(cat or "")
                if et:
                    put_edge(Edge(type=et, src=app_id, dst=cid, confidence=conf, source=src,
                                  props={"env_var": var, "namespace": ns, "env": unit.env}))


SCANNER = ManifestScanner
