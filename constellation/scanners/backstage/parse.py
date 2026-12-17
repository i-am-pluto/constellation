"""Pure parsing of Backstage catalog-info.yaml text into graph nodes and edges.

Mapping: Component/API/Resource -> Application (props.backstage_kind), System -> grouping
(props.system on members, no node), Group -> Party(team), User -> Party(person).
Explicit fields get confidence 0.9; facts only implied by a reference or annotation get less.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import yaml

from constellation.graph.models import Edge, EdgeType, Node, NodeType, scanner_source
from constellation.scanners.base import ScanResult

log = logging.getLogger(__name__)

SCANNER_NAME = "backstage"
SOURCE = scanner_source(SCANNER_NAME)
CONF_EXPLICIT = 0.90  # explicit fields in the file
CONF_REFERENCED = 0.75  # entity only named by a reference (stub, real entity may live elsewhere)
CONF_HINT = 0.70  # connector hints derived from annotations

_APP_KINDS = {"component", "api", "resource"}
_SECRET_KEY = re.compile(r"(token|secret|password|passwd|credential|api[-_]?key|integration[-_]?key|routing[-_]?key)", re.I)
_REF = re.compile(r"^(?:(?P<kind>[A-Za-z]+):)?(?:(?P<ns>[^/:\s]+)/)?(?P<name>[^/:\s]+)$")


def load_documents(text: str) -> list[dict[str, Any]]:
    try:
        docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]
    except yaml.YAMLError as exc:
        log.warning("backstage: unparseable yaml: %s", exc)
        return []
    return docs


def parse_ref(ref: Any, default_kind: str) -> tuple[str, str] | None:
    """'kind:ns/name' | 'ns/name' | 'name' -> (kind, key). key carries the namespace unless 'default'."""
    if not isinstance(ref, str):
        return None
    m = _REF.match(ref.strip())
    if not m:
        return None
    kind = (m["kind"] or default_kind).lower()
    ns = (m["ns"] or "default").lower()
    name = m["name"].lower()
    return kind, name if ns == "default" else f"{ns}/{name}"


def app_id(kind: str, key: str) -> str:
    return f"application:{key}" if kind == "component" else f"application:{kind}/{key}"


def party_id(key: str) -> str:
    return f"party:{key}"


def redact_annotations(annotations: dict[str, Any]) -> dict[str, Any]:
    """Keep every annotation (unknown ones included) but never carry secret-looking values."""
    return {k: ("[redacted]" if _SECRET_KEY.search(str(k)) else v) for k, v in annotations.items()}


def _strip_creds(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.username or parts.password:
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))
    return url


def _connector(category: str, subtype: str) -> Node:
    return Node(
        id=f"connector:{subtype}", type=NodeType.CONNECTOR, name=subtype,
        props={"category": category, "subtype": subtype, "endpoint_ref": None},
        confidence=CONF_HINT, source=SOURCE,
    )


def connector_hints(annotations: dict[str, Any]) -> list[tuple[str, str, EdgeType, dict[str, Any], str]]:
    """-> [(category, subtype, edge_type, scope, from)] where from is 'app' or 'repo'."""
    hints: list[tuple[str, str, EdgeType, dict[str, Any], str]] = []
    str_ann = {k: v for k, v in annotations.items() if isinstance(v, str) and v}
    for key, val in str_ann.items():
        k = key.lower()
        if k in ("github.com/project-slug", "gitlab.com/project-slug"):
            hints.append(("source_control", k.split(".")[0], EdgeType.HOSTED_IN, {"project_slug": val}, "repo"))
        elif k in ("backstage.io/source-location", "backstage.io/managed-by-location"):
            url = _strip_creds(val.split(":", 1)[1] if val.startswith(("url:", "file:")) else val)
            host = (urlsplit(url).hostname or "").lower()
            sub = "github" if "github" in host else "gitlab" if "gitlab" in host else None
            if sub:
                hints.append(("source_control", sub, EdgeType.HOSTED_IN, {"location": url}, "repo"))
        elif k == "jira/project-key":
            hints.append(("task_tracking", "jira", EdgeType.TRACKED_IN, {"project_key": val}, "app"))
        elif k == "pagerduty.com/service-id":
            hints.append(("alerting", "pagerduty", EdgeType.ALERTS_TO, {"service_id": val}, "app"))
        elif k.startswith("slack") and k.endswith(("/channel", "/channel-id", "/channel-name")):
            hints.append(("communication", "slack", EdgeType.NOTIFIES_VIA, {"channel": val}, "app"))
    return hints


def parse_catalog(text: str, rel_path: str, repo_id: str) -> ScanResult:
    nodes: dict[str, Node] = {}
    edges: dict[str, Edge] = {}

    def put_node(n: Node) -> None:
        old = nodes.get(n.id)
        if old is None or n.confidence > old.confidence:
            nodes[n.id] = n

    def put_edge(type_: EdgeType, src: str, dst: str, conf: float, props: dict[str, Any] | None = None) -> None:
        e = Edge(type=type_, src=src, dst=dst, confidence=conf, source=SOURCE,
                 props={"catalog_file": rel_path, **(props or {})})
        old = edges.get(e.id)
        if old is None or e.confidence > old.confidence:
            edges[e.id] = e

    def stub_app(kind: str, key: str) -> str:
        nid = app_id(kind, key)
        put_node(Node(id=nid, type=NodeType.APPLICATION, name=key.split("/")[-1], confidence=CONF_REFERENCED,
                      source=SOURCE, props={"backstage_kind": kind, "referenced_only": True,
                                            "catalog_file": rel_path}))
        return nid

    def stub_party(kind: str, key: str) -> str:
        nid = party_id(key)
        put_node(Node(id=nid, type=NodeType.PARTY, name=key.split("/")[-1], confidence=CONF_REFERENCED,
                      source=SOURCE, props={"kind": "person" if kind == "user" else "team",
                                            "referenced_only": True, "catalog_file": rel_path}))
        return nid

    docs = [d for d in load_documents(text) if str(d.get("kind", "")).lower() in
            _APP_KINDS | {"system", "group", "user"}]
    systems: dict[str, dict[str, Any]] = {}
    for d in docs:
        if str(d["kind"]).lower() == "system":
            ref = parse_ref((d.get("metadata") or {}).get("name"), "system")
            if ref:
                systems[ref[1]] = d

    for d in docs:
        kind = str(d["kind"]).lower()
        meta = d.get("metadata") or {}
        spec = d.get("spec") or {}
        ref = parse_ref(meta.get("name"), kind)
        if not ref or kind == "system":
            continue
        key = ref[1]
        annotations = meta.get("annotations") or {}
        if not isinstance(annotations, dict):
            annotations = {}

        if kind in ("group", "user"):
            props: dict[str, Any] = {"kind": "team" if kind == "group" else "person",
                                     "backstage_kind": kind, "catalog_file": rel_path}
            if kind == "group":
                props["type"] = spec.get("type")
                props["parent"] = spec.get("parent")
                props["children"] = spec.get("children") or []
            else:  # reporting structure only; no profile/contact data is copied
                props["member_of"] = spec.get("memberOf") or []
            put_node(Node(id=party_id(key), type=NodeType.PARTY, name=key.split("/")[-1], props=props,
                          confidence=CONF_EXPLICIT, source=SOURCE))
            continue

        nid = app_id(kind, key)
        props = {
            "backstage_kind": kind,
            "catalog_file": rel_path,
            "type": spec.get("type"),
            "lifecycle": spec.get("lifecycle"),
            "description": meta.get("description"),
            "tags": meta.get("tags") or [],
            "labels": meta.get("labels") or {},
            "annotations": redact_annotations(annotations),
        }
        sys_ref = parse_ref(spec.get("system"), "system")
        if sys_ref:
            props["system"] = sys_ref[1]
            sysdoc = systems.get(sys_ref[1])
            if sysdoc:
                props["system_description"] = (sysdoc.get("metadata") or {}).get("description")
        props = {k: v for k, v in props.items() if v not in (None, [], {})} | {"backstage_kind": kind}
        put_node(Node(id=nid, type=NodeType.APPLICATION, name=key.split("/")[-1], props=props,
                      confidence=CONF_EXPLICIT, source=SOURCE))
        put_edge(EdgeType.CONTAINS, repo_id, nid, CONF_EXPLICIT)

        owner = parse_ref(spec.get("owner"), "group")
        if owner and owner[0] in ("group", "user"):
            put_edge(EdgeType.OWNED_BY, nid, stub_party(*owner), CONF_EXPLICIT)

        for field in ("dependsOn", "consumesApis"):
            for target in spec.get(field) or []:
                t = parse_ref(target, "api" if field == "consumesApis" else "component")
                if t and t[0] in _APP_KINDS:
                    put_edge(EdgeType.DEPENDS_ON, nid, stub_app(*t), CONF_EXPLICIT, {"via": field})
        for target in spec.get("providesApis") or []:
            t = parse_ref(target, "api")
            if t and t[0] in _APP_KINDS:
                put_edge(EdgeType.CALLED_BY, nid, stub_app(*t), CONF_EXPLICIT, {"via": "providesApis"})

        for category, subtype, etype, scope, origin in connector_hints(annotations):
            conn = _connector(category, subtype)
            put_node(conn)
            src = repo_id if origin == "repo" else nid
            put_edge(etype, src, conn.id, CONF_HINT, {"scope": scope, "hint": "annotation"})

    return ScanResult(nodes=list(nodes.values()), edges=list(edges.values()))
