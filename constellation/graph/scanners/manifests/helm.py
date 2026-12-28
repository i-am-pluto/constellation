"""Helm charts: `helm template` when a helm binary works offline, else a values-only synthesis
(lower confidence). One unit per environment values file."""

from __future__ import annotations

import posixpath
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from constellation.graph.scanners.manifests.helm_values import merged_values, synthesize
from constellation.graph.scanners.manifests.models import CONF_PARSED, CONF_VALUES_ONLY, Unit
from constellation.graph.scanners.manifests.yaml_documents import is_resource, load_map

HelmRunner = Callable[[Path, list[Path]], "str | None"]


def default_helm_runner(chart_dir: Path, value_files: list[Path]) -> str | None:
    if not shutil.which("helm"):
        return None
    cmd = ["helm", "template", chart_dir.name, str(chart_dir)]
    for v in value_files:
        cmd += ["-f", str(v)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 and out.stdout.strip() else None


def _load_chart(root: Path, chart_dir: str) -> dict[str, Any]:
    chart = load_map(root / chart_dir / "Chart.yaml") if (root / chart_dir / "Chart.yaml").is_file() else {}
    if not chart:
        chart = load_map(root / chart_dir / "Chart.yml")
    return chart


def _env_value_files(chart_dir: str, files_under: list[str]) -> dict[str, str]:
    """env -> values file, for values-<env>.yaml and values.<env>.yaml beside the chart."""
    env_files: dict[str, str] = {}
    for rel in files_under:
        fn = posixpath.basename(rel)
        if posixpath.dirname(rel) != chart_dir:
            continue
        for pre in ("values-", "values."):
            if fn.startswith(pre) and fn.endswith((".yaml", ".yml")) and fn != f"values.{fn.rsplit('.', 1)[1]}":
                env_files[fn[len(pre):].rsplit(".", 1)[0]] = rel
    return env_files


def _rendered_resources(rendered: str) -> list[dict[str, Any]]:
    try:
        return [d for d in yaml.safe_load_all(rendered) if isinstance(d, dict) and is_resource(d)]
    except yaml.YAMLError:
        return []


def _environment_unit(root: Path, chart_dir: str, chart_name: str, env: str, value_paths: list[Path],
                      used: set[str], runner: HelmRunner) -> Unit:
    rendered = runner(root / chart_dir, value_paths)
    if rendered:
        docs = _rendered_resources(rendered)
        if docs:
            return Unit("helm-template", env, docs, used, CONF_PARSED, chart_dir or ".")
    resources = synthesize(chart_name, merged_values(value_paths))
    return Unit("helm-values", env, resources, used, CONF_VALUES_ONLY, chart_dir or ".")


def helm_units(root: Path, chart_dir: str, files_under: list[str], runner: HelmRunner | None = None
               ) -> list[Unit]:
    runner = runner or default_helm_runner
    chart = _load_chart(root, chart_dir)
    if chart.get("type") == "library":
        return []
    cname = str(chart.get("name") or posixpath.basename(chart_dir) or "chart")
    base_vals = root / chart_dir / "values.yaml"
    env_files = _env_value_files(chart_dir, files_under)
    units: list[Unit] = []
    for env, rel in sorted(env_files.items()) or [("default", "")]:
        value_paths = ([base_vals] if base_vals.is_file() else []) + ([root / rel] if rel else [])
        used = {str(p.relative_to(root)) for p in value_paths}
        used.add(posixpath.join(chart_dir, "Chart.yaml") if chart_dir else "Chart.yaml")
        used |= {f for f in files_under if "/templates/" in f"/{f}"}
        units.append(_environment_unit(root, chart_dir, cname, env, value_paths, used, runner))
    return units
