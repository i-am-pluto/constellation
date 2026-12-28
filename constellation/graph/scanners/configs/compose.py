"""docker-compose scanner: services -> Deployments, depends_on -> depends_on edges."""

from __future__ import annotations

import re
from typing import Any
from pathlib import PurePosixPath

from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.scanners.configs.builder import EXPLICIT, WEAK_EXPLICIT, Builder, application_for
from constellation.graph.scanners.configs.config_scanner import ConfigScanner, load_yaml
from constellation.graph.scanners.configs.naming import slug


def _container_ports(svc: dict) -> list[str]:
    ports: list[str] = []
    for p in svc.get("ports") or []:
        if isinstance(p, dict):
            if p.get("target") is not None:
                ports.append(str(p["target"]))
        else:
            ports.append(re.split(r"[:/]", str(p).split("/")[0])[-1] if ":" in str(p) else str(p).split("/")[0])
    ports += [str(p).split("/")[0] for p in svc.get("expose") or []]
    return ports


class ComposeScanner(ConfigScanner):
    name = "config-compose"

    @staticmethod
    def matches(rel: str) -> bool:
        return bool(re.fullmatch(r"(docker-)?compose(\..+)?\.ya?ml", PurePosixPath(rel).name.lower()))

    def parse(self, ctx, rel, text, b: Builder) -> None:
        doc = load_yaml(text)
        services = doc.get("services") if isinstance(doc, dict) else None
        if not isinstance(services, dict):
            return
        repo = slug(ctx.name)
        ids = {s: f"deployment:{repo}:compose:{slug(str(s))}" for s in services}
        external = _external_networks(doc.get("networks"))
        for sname, svc in services.items():
            svc = svc if isinstance(svc, dict) else {}
            build = svc.get("build")
            props = {"kind": "compose", "path": rel, "service": str(sname), "image": svc.get("image"),
                     "built_from_source": build is not None, "exposed_ports": _container_ports(svc),
                     "external_networks": [external[n] for n in _service_networks(svc) if n in external]}
            dep = b.node(NodeType.DEPLOYMENT, ids[sname].split(":", 1)[1], str(sname), props, EXPLICIT)
            if build is not None:  # image-only services are third-party; only built ones are our applications
                app = application_for(b, ctx, str(sname), conf=WEAK_EXPLICIT)
                b.edge(EdgeType.DEPLOYED_AS, app, dep, WEAK_EXPLICIT)
            dependencies = svc.get("depends_on") or []
            names = list(dependencies) if isinstance(dependencies, (list, dict)) else []
            for target in names:
                if target in ids:
                    b.edge(EdgeType.DEPENDS_ON, dep, ids[target], EXPLICIT)


def _external_networks(networks: Any) -> dict[str, str]:
    """Top-level networks declared `external: true`, by compose key -> the network's real name. Services on the
    same external network can reach each other (and shared services such as a database) by container name."""
    if not isinstance(networks, dict):
        return {}
    return {str(key): str(net.get("name") or key) for key, net in networks.items()
            if isinstance(net, dict) and net.get("external")}


def _service_networks(svc: dict) -> list[str]:
    """The networks a service joins; a service that names none joins `default`."""
    networks = svc.get("networks")
    if isinstance(networks, (list, dict)):
        return [str(n) for n in networks]
    return ["default"]
