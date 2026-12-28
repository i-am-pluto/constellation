"""Dockerfile scanner: base image, exposed ports, entrypoint -> Deployment (+ inferred Application)."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

from constellation.graph.model.models import EdgeType, NodeType
from constellation.graph.scanners.configs.builder import EXPLICIT, WEAK_EXPLICIT, Builder, application_for
from constellation.graph.scanners.configs.config_scanner import ConfigScanner
from constellation.graph.scanners.configs.naming import dir_of, slug


def _logical_lines(text: str) -> list[str]:
    out: list[str] = []
    buf = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not buf and (not line or line.startswith("#")):
            continue
        if buf and line.startswith("#"):
            continue
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        out.append((buf + line).strip())
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _exec_or_shell(arg: str) -> str:
    arg = arg.strip()
    if arg.startswith("["):
        try:
            return " ".join(json.loads(arg))
        except (ValueError, TypeError):
            pass
    return arg


def parse_dockerfile(text: str) -> dict:
    stages: list[dict] = []
    ports: list[str] = []
    entrypoint = cmd = None
    for line in _logical_lines(text):
        op, _, rest = line.partition(" ")
        op = op.upper()
        if op == "FROM":
            m = re.match(r"(?:--\S+\s+)*(\S+)(?:\s+as\s+(\S+))?", rest.strip(), re.I)
            if m:
                stages.append({"image": m.group(1), "as": m.group(2)})
                ports, entrypoint, cmd = [], None, None  # final stage wins
        elif op == "EXPOSE":
            ports += [p.split("/")[0] for p in rest.split()]
        elif op == "ENTRYPOINT":
            entrypoint = _exec_or_shell(rest)
        elif op == "CMD":
            cmd = _exec_or_shell(rest)
    final = stages[-1]["image"] if stages else None
    return {"base_image": final, "stages": [s["image"] for s in stages], "exposed_ports": ports,
            "entrypoint": entrypoint, "cmd": cmd}


class DockerfileScanner(ConfigScanner):
    name = "config-dockerfile"

    @staticmethod
    def matches(rel: str) -> bool:
        n = PurePosixPath(rel).name.lower()
        return n == "dockerfile" or n.startswith("dockerfile.") or n.endswith(".dockerfile")

    def parse(self, ctx, rel, text, b: Builder) -> None:
        info = parse_dockerfile(text)
        if not info["base_image"]:
            return
        d = dir_of(rel)
        dep = b.node(NodeType.DEPLOYMENT, f"{slug(ctx.name)}:docker:{slug(d)}:{slug(PurePosixPath(rel).name)}",
                     f"{ctx.name} image ({rel})", {"kind": "dockerfile", "path": rel, **info}, EXPLICIT)
        app_name = PurePosixPath(d).name if d else ctx.name
        app = application_for(b, ctx, app_name, conf=WEAK_EXPLICIT)  # which application is a guess
        b.edge(EdgeType.DEPLOYED_AS, app, dep, WEAK_EXPLICIT)
