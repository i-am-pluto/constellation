"""Terraform scanner: resources/modules -> code_facts; one Deployment per directory with cluster/queue/bucket refs."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.scanners.configs.builder import EXPLICIT, HINT, Builder
from constellation.graph.scanners.configs.config_scanner import ConfigScanner
from constellation.graph.scanners.configs.naming import dir_of, slug
from constellation.graph.scanners.walker import walk_repo

CLUSTER_TYPES = {"aws_eks_cluster": "eks", "google_container_cluster": "gke", "azurerm_kubernetes_cluster": "aks"}
QUEUE_TYPES = {"aws_sqs_queue", "aws_sns_topic", "aws_mq_broker", "aws_msk_cluster", "google_pubsub_topic",
               "azurerm_servicebus_queue", "azurerm_servicebus_topic"}
BUCKET_TYPES = {"aws_s3_bucket", "google_storage_bucket", "azurerm_storage_container"}
SEARCH_TYPES = {"aws_opensearch_domain", "aws_elasticsearch_domain"}

_HEADER = re.compile(r'^[ \t]*(resource|module|data)[ \t]+"([^"]+)"(?:[ \t]+"([^"]+)")?[ \t]*\{', re.M)


def _body(text: str, start: int) -> str:
    """Text inside the braces opening at text[start-1]; string literals and comments are skipped."""
    depth, i, n = 1, start, len(text)
    while i < n and depth:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        i += 1
    return text[start:i - 1]


def _attr(body: str, name: str) -> str | None:
    m = re.search(rf'^[ \t]*{name}[ \t]*=[ \t]*"([^"]*)"', body, re.M)
    return m.group(1) if m else None


def parse_terraform(text: str) -> dict:
    resources, modules = [], []
    for m in _HEADER.finditer(text):
        kind, a, b_ = m.group(1), m.group(2), m.group(3)
        body = _body(text, m.end())
        if kind == "module":
            modules.append({"name": a, "source": _attr(body, "source"), "version": _attr(body, "version")})
        elif kind == "resource" and b_:
            resources.append({"type": a, "name": b_,
                              "label": _attr(body, "name") or _attr(body, "bucket") or _attr(body, "cluster_name")})
    return {"resources": resources, "modules": modules}


class TerraformScanner(ConfigScanner):
    name = "config-terraform"

    @staticmethod
    def matches(rel: str) -> bool:
        return PurePosixPath(rel).suffix == ".tf"

    def scan(self, repo_ctx, changed_files=None):
        b = Builder(self.name)
        by_dir = self._collect_by_directory(repo_ctx, self._files_to_parse(repo_ctx, changed_files), b)
        for d, agg in sorted(by_dir.items()):
            self._add_deployment(repo_ctx, d, agg, b)
        return b.result()

    def _files_to_parse(self, repo_ctx, changed_files) -> list[str]:
        """One Deployment per directory aggregates all its .tf files, so whole touched dirs are re-parsed."""
        all_tf = [e.path for e in walk_repo(repo_ctx.root) if self.matches(e.path)]
        if changed_files is not None:
            dirs = {dir_of(p) for p in changed_files if self.matches(p)}
            all_tf = [p for p in all_tf if dir_of(p) in dirs]
        return all_tf

    def _collect_by_directory(self, repo_ctx, paths: list[str], b: Builder) -> dict[str, dict]:
        """Resources and modules per directory; each is also recorded as a code fact."""
        by_dir: dict[str, dict] = {}
        for rel in sorted(paths):
            text = (Path(repo_ctx.root) / rel).read_text(encoding="utf-8", errors="replace")
            info = parse_terraform(text)
            agg = by_dir.setdefault(dir_of(rel), {"resources": [], "modules": []})
            for kind in ("resources", "modules"):
                for item in info[kind]:
                    agg[kind].append({**item, "path": rel})
                    fkind = "terraform_resource" if kind == "resources" else "terraform_module"
                    key = f"{item['type']}.{item['name']}" if kind == "resources" else item["name"]
                    b.fact(repo_ctx.repo_id, fkind, f"{dir_of(rel) or '.'}:{key}", rel, item, EXPLICIT)
        return by_dir

    def _add_deployment(self, repo_ctx, d: str, agg: dict, b: Builder) -> None:
        res = agg["resources"]
        clusters = [r for r in res if r["type"] in CLUSTER_TYPES]
        props = {
            "kind": "terraform", "path": d or ".",
            "modules": sorted({m["source"] or m["name"] for m in agg["modules"]}),
            "clusters": sorted(r["name"] for r in clusters),
            "queues": sorted(r["name"] for r in res if r["type"] in QUEUE_TYPES),
            "buckets": sorted(r["name"] for r in res if r["type"] in BUCKET_TYPES),
            "resource_count": len(res),
        }
        dep = b.node(NodeType.DEPLOYMENT, f"{slug(repo_ctx.name)}:tf:{slug(d)}",
                     f"{repo_ctx.name} terraform {d or '.'}", props, EXPLICIT)
        for sub in sorted({CLUSTER_TYPES[r["type"]] for r in clusters}):
            b.edge(EdgeType.HOSTED_IN, dep, b.connector("runtime", sub, HINT), HINT)
        if any(r["type"] in SEARCH_TYPES for r in res):
            b.edge(EdgeType.LOGS_IN, dep, b.connector("logs", "opensearch", HINT), HINT)
