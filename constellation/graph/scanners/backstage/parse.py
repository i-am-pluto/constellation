"""Pure parsing of Backstage catalog-info.yaml text into graph nodes and edges.

Mapping: Component/API/Resource -> Application (props.backstage_kind), System -> grouping
(props.system on members, no node), Group -> Party(team), User -> Party(person).
Explicit fields get confidence 0.9; facts only implied by a reference or annotation get less.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import yaml

from constellation.graph.model.models import EdgeType, Node, NodeType, scanner_source
from constellation.graph.scanners.backstage.catalog_graph import CatalogGraph
from constellation.graph.scanners.backstage.connector_hints import connector_hints
from constellation.graph.scanners.models import ScanResult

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


def _connector(category: str, subtype: str) -> Node:
    return Node(
        id=f"connector:{subtype}", type=NodeType.CONNECTOR, name=subtype,
        props={"category": category, "subtype": subtype, "endpoint_ref": None},
        confidence=CONF_HINT, source=SOURCE,
    )


def parse_catalog(text: str, rel_path: str, repo_id: str) -> ScanResult:
    graph = CatalogGraph(SOURCE, rel_path, CONF_REFERENCED)
    docs = [d for d in load_documents(text) if str(d.get("kind", "")).lower() in
            _APP_KINDS | {"system", "group", "user"}]
    systems = _systems_by_key(docs)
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
            _add_party(graph, kind, key, spec)
            continue
        nid = _add_application(graph, kind, key, repo_id,
                               _application_props(kind, meta, spec, annotations, rel_path, systems))
        _add_owner(graph, nid, spec)
        _add_relations(graph, nid, spec)
        _add_connectors(graph, nid, repo_id, annotations)
    return graph.result()


def _systems_by_key(docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    systems: dict[str, dict[str, Any]] = {}
    for d in docs:
        if str(d["kind"]).lower() == "system":
            ref = parse_ref((d.get("metadata") or {}).get("name"), "system")
            if ref:
                systems[ref[1]] = d
    return systems


def _add_party(graph: CatalogGraph, kind: str, key: str, spec: dict[str, Any]) -> None:
    props: dict[str, Any] = {"kind": "team" if kind == "group" else "person",
                             "backstage_kind": kind, "catalog_file": graph.catalog_file}
    if kind == "group":
        props["type"] = spec.get("type")
        props["parent"] = spec.get("parent")
        props["children"] = spec.get("children") or []
    else:  # reporting structure only; no profile/contact data is copied
        props["member_of"] = spec.get("memberOf") or []
    graph.put_node(Node(id=party_id(key), type=NodeType.PARTY, name=key.split("/")[-1], props=props,
                        confidence=CONF_EXPLICIT, source=SOURCE))


def _add_application(graph: CatalogGraph, kind: str, key: str, repo_id: str, props: dict[str, Any]) -> str:
    nid = app_id(kind, key)
    graph.put_node(Node(id=nid, type=NodeType.APPLICATION, name=key.split("/")[-1], props=props,
                        confidence=CONF_EXPLICIT, source=SOURCE))
    graph.put_edge(EdgeType.CONTAINS, repo_id, nid, CONF_EXPLICIT)
    return nid


def _application_props(kind: str, meta: dict[str, Any], spec: dict[str, Any], annotations: dict[str, Any],
                       rel_path: str, systems: dict[str, dict[str, Any]]) -> dict[str, Any]:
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
    return {k: v for k, v in props.items() if v not in (None, [], {})} | {"backstage_kind": kind}


def _add_owner(graph: CatalogGraph, nid: str, spec: dict[str, Any]) -> None:
    owner = parse_ref(spec.get("owner"), "group")
    if owner and owner[0] in ("group", "user"):
        kind, key = owner
        party = graph.put_referenced(NodeType.PARTY, party_id(key), key,
                                     {"kind": "person" if kind == "user" else "team"})
        graph.put_edge(EdgeType.OWNED_BY, nid, party, CONF_EXPLICIT)


def _add_relations(graph: CatalogGraph, nid: str, spec: dict[str, Any]) -> None:
    for field, edge_type, default_kind in (("dependsOn", EdgeType.DEPENDS_ON, "component"),
                                           ("consumesApis", EdgeType.DEPENDS_ON, "api"),
                                           ("providesApis", EdgeType.CALLED_BY, "api")):
        for target in spec.get(field) or []:
            t = parse_ref(target, default_kind)
            if t and t[0] in _APP_KINDS:
                kind, key = t
                app = graph.put_referenced(NodeType.APPLICATION, app_id(kind, key), key, {"backstage_kind": kind})
                graph.put_edge(edge_type, nid, app, CONF_EXPLICIT, {"via": field})


def _add_connectors(graph: CatalogGraph, nid: str, repo_id: str, annotations: dict[str, Any]) -> None:
    for category, subtype, etype, scope, origin in connector_hints(annotations):
        conn = _connector(category, subtype)
        graph.put_node(conn)
        src = repo_id if origin == "repo" else nid
        graph.put_edge(etype, src, conn.id, CONF_HINT, {"scope": scope, "hint": "annotation"})
