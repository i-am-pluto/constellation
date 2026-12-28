"""Reading k8s YAML files safely inside the repository, and a plain file as a unit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from constellation.graph.scanners.manifests.models import CONF_PARSED, Unit

ENV_WORDS = {
    "dev", "development", "qa", "test", "uat", "stage", "staging", "preprod", "prod", "production",
}


def load_docs(path: Path) -> list[dict[str, Any]]:
    try:
        docs = list(yaml.safe_load_all(path.read_text(encoding="utf-8", errors="replace")))
    except yaml.YAMLError:
        return []
    return [d for d in docs if isinstance(d, dict)]


def load_map(path: Path) -> dict[str, Any]:
    docs = load_docs(path)
    return docs[0] if docs else {}


def is_resource(d: dict[str, Any]) -> bool:
    return isinstance(d.get("kind"), str) and isinstance(d.get("apiVersion"), str) and isinstance(
        d.get("metadata"), dict
    )


def inside(root: Path, rel: str) -> bool:
    try:
        (root / rel).resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def env_from_parts(parts: list[str]) -> str | None:
    for p in reversed(parts):
        stem = p.rsplit(".", 1)[0] if "." in p else p
        for tok in (stem.lower(), *stem.lower().replace("_", "-").split("-")):
            if tok in ENV_WORDS:
                return tok
    return None


def plain_unit(root: Path, rel: str) -> Unit | None:
    res = [d for d in load_docs(root / rel) if is_resource(d)]
    if not res:
        return None
    env = env_from_parts(rel.split("/")) or "default"
    return Unit("k8s", env, res, {rel}, CONF_PARSED, rel)
