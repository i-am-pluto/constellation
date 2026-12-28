"""Deterministic scanner: k8s YAML, Helm charts and Kustomize overlays -> Application / Deployment /
Connector nodes and deployed_as (+ typed connector) edges. Scope (namespace, labels, env var) goes on
edges, never on Connector nodes."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from constellation.graph.model.models import Edge, EdgeType, Node, NodeType, scanner_source
from constellation.graph.scanners.models import RepoContext, ScanResult
from constellation.graph.scanners.ports import Scanner
from constellation.graph.scanners.manifests.collected_graph import CollectedGraph
from constellation.graph.scanners.manifests.helm import HelmRunner
from constellation.graph.scanners.manifests.models import Unit, Workload
from constellation.graph.scanners.manifests.unit_discovery import CHART_FILES, discover_units
from constellation.graph.scanners.manifests.workloads import (
    deployment_props,
    ingress_hosts,
    matching_services,
    plan_workloads,
    pod_template,
    workload_labels,
)
from constellation.graph.scanners.manifests.yaml_documents import plain_unit
from constellation.graph.scanners.walker import walk_repo

APP_CONF = 0.90
CONNECTOR_CONF = 0.60

_HOSTLIKE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$")
_VAR_HINT = re.compile(r"(URL|URI|HOST|ENDPOINT|ADDR|SERVER|DSN)", re.I)
_LOCAL_SUFFIXES = (".svc", ".cluster.local", ".local", ".localhost")

# (category, tokens). Generic words only; subtype is never guessed.
_CATEGORY_TOKENS: tuple[tuple[str, frozenset[str]], ...] = (
    ("logs", frozenset({"log", "logs", "logging", "search"})),
    ("alerts", frozenset({"alert", "alerts", "alerts", "oncall", "pager"})),
    ("comms", frozenset({"chat", "notify", "notification", "notifications", "smtp"})),
    ("tracking", frozenset({"tracker", "tickets", "issues"})),
    ("cost", frozenset({"cost", "costs", "billing"})),
    ("runtime", frozenset({"k8s", "kube", "kubernetes"})),
    ("source", frozenset({"git", "scm"})),
    ("docs", frozenset({"wiki", "docs"})),
)
_CATEGORY_EDGE = {
    "logs": EdgeType.LOGS_IN,
    "alerts": EdgeType.ALERTS_TO,
    "comms": EdgeType.NOTIFIES_VIA,
    "tracking": EdgeType.TRACKED_IN,
    "cost": EdgeType.COSTS_IN,
    "runtime": EdgeType.OBSERVED_IN,
    "docs": EdgeType.DOCUMENTED_IN,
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


class ManifestScanner(Scanner):
    name = "k8s-manifests"

    def __init__(self, helm_runner: HelmRunner | None = None) -> None:
        self._helm_runner = helm_runner

    def supports(self, repo_ctx: RepoContext) -> bool:
        for e in walk_repo(repo_ctx.root):
            if e.kind in ("kustomize",) or posixpath.basename(e.path).lower() in CHART_FILES:
                return True
            if e.kind in ("yaml", "helm") and plain_unit(repo_ctx.root, e.path):
                return True
        return False

    def scan(self, repo_ctx: RepoContext, changed_files: Sequence[str] | None = None) -> ScanResult:
        changed = None if changed_files is None else {c.replace("\\", "/") for c in changed_files}
        src = scanner_source(self.name)
        graph = CollectedGraph()
        for unit in discover_units(repo_ctx.root, changed, self._helm_runner):
            self._emit_unit(repo_ctx, unit, src, graph)
        return graph.result()

    def _emit_unit(self, ctx: RepoContext, unit: Unit, src: str, graph: CollectedGraph) -> None:
        services = [r for r in unit.resources if r.get("kind") == "Service"]
        ingresses = [r for r in unit.resources if r.get("kind") == "Ingress"]
        for workload in plan_workloads(unit):
            self._emit_workload(ctx, unit, workload, services, ingresses, src, graph)

    def _emit_workload(self, ctx: RepoContext, unit: Unit, workload: Workload, services: list[dict[str, Any]],
                       ingresses: list[dict[str, Any]], src: str, graph: CollectedGraph) -> None:
        w, app, key = workload.resource, workload.app, workload.key
        template = pod_template(w)
        labels = workload_labels(w, template)
        ns = (w.get("metadata") or {}).get("namespace")
        containers = ((template.get("spec") or {}).get("containers") or [])
        matched = matching_services(services, labels)
        props = deployment_props(unit, w, containers, matched, ingress_hosts(ingresses, matched))
        conf = unit.confidence
        app_conf = min(conf, APP_CONF)
        app_id, dep_id = f"application:{app}", f"deployment:{key}"
        graph.put_node(Node(id=app_id, type=NodeType.APPLICATION, name=app, confidence=app_conf, source=src))
        graph.put_node(Node(id=dep_id, type=NodeType.DEPLOYMENT, name=key, props=props, confidence=conf, source=src))
        graph.put_edge(Edge(type=EdgeType.DEPLOYED_AS, src=app_id, dst=dep_id, confidence=conf, source=src,
                            props={"namespace": ns, "env": unit.env, "workload_kind": w["kind"],
                                   "labels": dict(sorted(labels.items()))}))
        if ctx.repo_id:
            graph.put_edge(Edge(type=EdgeType.CONTAINS, src=ctx.repo_id, dst=app_id, confidence=app_conf, source=src))
        self._emit_connectors(unit, containers, app_id, ns, src, graph)

    def _emit_connectors(self, unit: Unit, containers: list[dict[str, Any]], app_id: str, ns: str | None,
                         src: str, graph: CollectedGraph) -> None:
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
                graph.put_node(Node(id=cid, type=NodeType.CONNECTOR, name=host, props=props, confidence=conf,
                                    source=src))
                et = _CATEGORY_EDGE.get(cat or "")
                if et:
                    graph.put_edge(Edge(type=et, src=app_id, dst=cid, confidence=conf, source=src,
                                        props={"env_var": var, "namespace": ns, "env": unit.env}))


SCANNER = ManifestScanner
