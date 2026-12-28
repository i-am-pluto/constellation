"""Claude plugin bundles: fetching a vendor's plugin and reading what it ships.

A plugin is a directory with `.claude-plugin/plugin.json`, skills in `skills/<name>/SKILL.md` and MCP servers
in `.mcp.json` (either `{"mcpServers": {...}}` or the bare map) or inline in plugin.json. Bundles come from
outside, so reading one refuses anything that points out of the plugin directory and any oversized skill.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from constellation.integrations.vendors.exceptions import BundleError
from constellation.integrations.vendors.models import PluginManifest, SkillInfo

MAX_SKILL_BYTES = 256 * 1024
PLUGIN_ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}"
PYTHON_VAR = "${CONSTELLATION_PYTHON}"
GIT_SOURCE = re.compile(r"^(https://|ssh://|git@|file://)")
FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(\n|\Z)", re.S)


def _inside(root: Path, relative: str | Path) -> Path:
    """`relative` resolved inside `root`, following symlinks; BundleError if it lands outside."""
    real_root = Path(os.path.realpath(root))
    path = Path(os.path.realpath(real_root / relative))
    if not path.is_relative_to(real_root):
        raise BundleError(f"{relative} points outside the plugin directory")
    return path


def _load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError(f"{label} is not valid JSON: {exc}") from None


def _expand_root(value: Any, root: Path) -> Any:
    """Fill in ${CLAUDE_PLUGIN_ROOT}, and ${CONSTELLATION_PYTHON} (the interpreter running Constellation, which
    the built-in bundles use to start its local MCP server)."""
    if isinstance(value, str):
        return value.replace(PLUGIN_ROOT_VAR, str(root)).replace(PYTHON_VAR, sys.executable)
    if isinstance(value, list):
        return [_expand_root(v, root) for v in value]
    if isinstance(value, dict):
        return {k: _expand_root(v, root) for k, v in value.items()}
    return value


def _servers(raw: Any, root: Path, label: str) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise BundleError(f"{label} must be an object of MCP servers")
    raw = raw.get("mcpServers", raw)
    servers: dict[str, dict[str, Any]] = {}
    for name, config in raw.items():
        if not isinstance(config, dict):
            raise BundleError(f"MCP server {name!r} in {label} is not an object")
        config = _expand_root(config, root)
        config.setdefault("type", "stdio" if "command" in config else "http")
        servers[name] = config
    return servers


def _skill(path: Path, root: Path) -> SkillInfo:
    real = _inside(root, path.relative_to(root))
    if real.stat().st_size > MAX_SKILL_BYTES:
        raise BundleError(f"{path.relative_to(root)} is over 256 KB")
    text = real.read_text(encoding="utf-8", errors="replace")
    meta: dict[str, Any] = {}
    match = FRONTMATTER.match(text)
    if match:
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
    return SkillInfo(name=str(meta.get("name") or path.parent.name), description=str(meta.get("description") or ""),
                     path=path)


def _no_links_out(root: Path) -> None:
    """Every symlink in the bundle, file or directory, must point inside it (the bundle is copied as is)."""
    for dirpath, dirnames, filenames in os.walk(root):  # does not follow directory links: they are checked here
        for name in dirnames + filenames:
            entry = Path(dirpath) / name
            if entry.is_symlink():
                _inside(root, entry.relative_to(root))


def _read_manifest(root: Path) -> dict[str, Any]:
    """plugin.json of a bundle that has no links out of it."""
    manifest_path = root / ".claude-plugin" / "plugin.json"
    if not manifest_path.is_file():
        raise BundleError(f"{root} has no .claude-plugin/plugin.json")
    _inside(root, manifest_path.relative_to(root))
    _no_links_out(root)
    manifest = _load_json(manifest_path, "plugin.json")
    if not isinstance(manifest, dict) or not manifest.get("name"):
        raise BundleError("plugin.json needs a name")
    return manifest


def _skills(root: Path, manifest: dict[str, Any]) -> list[SkillInfo]:
    skills_dir = manifest.get("skills", "skills")
    skills: list[SkillInfo] = []
    for folder in [skills_dir] if isinstance(skills_dir, str) else list(skills_dir):
        base = _inside(root, folder)
        if base.is_dir():
            # Skills may be nested (skills/notion/<name>/SKILL.md), as Claude Code allows.
            skills += [_skill(root / Path(folder) / p.relative_to(base), root) for p in sorted(base.rglob("SKILL.md"))]
    return skills


def _declared_servers(root: Path, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Servers inline in plugin.json (or the file it names), overridden by .mcp.json."""
    servers: dict[str, dict[str, Any]] = {}
    inline = manifest.get("mcpServers")
    if isinstance(inline, str):
        servers.update(_servers(_load_json(_inside(root, inline), inline), root, inline))
    elif isinstance(inline, dict):
        servers.update(_servers(inline, root, "plugin.json"))
    mcp_json = root / ".mcp.json"
    if mcp_json.is_file():
        servers.update(_servers(_load_json(_inside(root, ".mcp.json"), ".mcp.json"), root, ".mcp.json"))
    return servers


def read_plugin(path: Path) -> PluginManifest:
    root = Path(path)
    manifest = _read_manifest(root)
    skills = _skills(root, manifest)
    servers = _declared_servers(root, manifest)
    return PluginManifest(name=str(manifest["name"]), description=str(manifest.get("description") or ""),
                          version=manifest.get("version"), skills=skills, servers=servers)


def fetch(source: str, dest_root: Path, vendor_id: str, *, ref: str | None = None, subdir: str | None = None) -> Path:
    """Copy a plugin from a local directory or a git URL to `dest_root/<vendor_id>`, replacing an earlier copy.

    Git sources are fetched at `ref` (a commit or branch; default branch when None) without history.
    """
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_root, prefix=".fetch-") as tmp:
        work = Path(tmp) / "src"
        if GIT_SOURCE.match(source):
            _git_fetch(source, ref, work)
        elif Path(source).is_dir():
            shutil.copytree(source, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        else:
            raise BundleError(f"source must be a plugin directory or a git URL, got {source!r}")
        plugin = _inside(work, subdir) if subdir else work
        if not plugin.is_dir():
            raise BundleError(f"{subdir} is not a directory in {source}")
        shutil.rmtree(plugin / ".git", ignore_errors=True)
        read_plugin(plugin)  # refuse a bad bundle before replacing a good copy
        dest = dest_root / vendor_id
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(str(plugin), dest)
    return dest


def _git_fetch(url: str, ref: str | None, work: Path) -> None:
    def git(*args: str) -> None:
        done = subprocess.run(["git", *args], capture_output=True, text=True, timeout=180,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if done.returncode != 0:
            raise BundleError(f"git {args[0]} failed: {done.stderr.strip()[-300:]}")

    if ref is None:
        git("clone", "--depth", "1", "--quiet", url, str(work))
        return
    work.mkdir(parents=True)
    git("-C", str(work), "init", "--quiet")
    git("-C", str(work), "fetch", "--depth", "1", "--quiet", url, ref)
    git("-C", str(work), "-c", "advice.detachedHead=false", "checkout", "--quiet", "FETCH_HEAD")
