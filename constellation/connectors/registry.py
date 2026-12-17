"""Plugin discovery and registry (T20).

Scans ``plugins/<category>/<subtype>/plugin.py`` (and the entry-point group
``constellation.connectors``), validates each plugin against its category interface and exposes
categories and plugins as plain data. Adding a tool = adding a directory; no core edit.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
import sys
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from types import ModuleType
from typing import Any

from constellation.connectors.base import Category, SubtypePlugin

ENTRY_POINT_GROUP = "constellation.connectors"
_PKG_ROOT = Path(__file__).resolve().parent
DEFAULT_PLUGINS_DIR = _PKG_ROOT / "plugins"
DEFAULT_CATEGORIES_DIR = _PKG_ROOT / "categories"


class RegistryError(Exception):
    pass


@dataclass
class CategoryInfo:
    name: str
    interface: type[Category] | None
    skill_path: Path | None  # None when the category SKILL.md is missing
    methods: list[str] = field(default_factory=list)
    plugins: list[str] = field(default_factory=list)  # subtype names

    def as_data(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "interface": self.interface.__name__ if self.interface else None,
            "skill_path": str(self.skill_path) if self.skill_path else None,
            "methods": self.methods,
            "plugins": self.plugins,
        }


def read_verification(plugin_dir: Path) -> dict[str, Any]:
    """Read ``verification.json``; missing or malformed means unverified."""
    f = plugin_dir / "verification.json"
    if not f.is_file():
        return {"verified": False, "checked_on": None, "notes": "no verification record"}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as exc:
        return {"verified": False, "checked_on": None, "notes": f"malformed verification record: {exc}"}
    checked_on, notes = data.get("checked_on"), data.get("notes")
    return {"verified": data.get("verified") is True,
            "checked_on": checked_on if isinstance(checked_on, str) else None,
            "notes": notes if isinstance(notes, str) else ""}


@dataclass
class PluginInfo:
    category: str
    subtype: str
    cls: type[SubtypePlugin]
    plugin_dir: Path
    skill_path: Path | None
    scripts_dir: Path | None
    origin: str  # "directory" | "entry_point"

    def as_data(self) -> dict[str, Any]:
        v = read_verification(self.plugin_dir)
        return {
            "verified": v["verified"],
            "checked_on": v["checked_on"],
            "verification_notes": v["notes"],
            "category": self.category,
            "subtype": self.subtype,
            "class": f"{self.cls.__module__}.{self.cls.__qualname__}",
            "plugin_dir": str(self.plugin_dir),
            "skill_path": str(self.skill_path) if self.skill_path else None,
            "scripts": sorted(p.name for p in self.scripts_dir.iterdir() if p.is_file())
            if self.scripts_dir else [],
            "origin": self.origin,
        }


def _visible_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))


def _load_module(file: Path, dotted: str, in_package: bool) -> ModuleType:
    """Import by dotted name for in-package files, by file location for external dirs."""
    if in_package:
        return importlib.import_module(dotted)
    name = "constellation_ext." + dotted
    spec = importlib.util.spec_from_file_location(name, file)
    if spec is None or spec.loader is None:
        raise RegistryError(f"cannot load {file}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def _classes_defined_in(mod: ModuleType, base: type) -> list[type]:
    return [c for _, c in inspect.getmembers(mod, inspect.isclass)
            if issubclass(c, base) and c.__module__ == mod.__name__]


def _public_methods(iface: type) -> list[str]:
    return sorted(n for n, v in vars(iface).items() if not n.startswith("_") and callable(v))


class Registry:
    def __init__(self, plugins_dir: Path | str | None = None, categories_dir: Path | str | None = None,
                 use_entry_points: bool = True) -> None:
        self.plugins_dir = Path(plugins_dir) if plugins_dir else DEFAULT_PLUGINS_DIR
        self.categories_dir = Path(categories_dir) if categories_dir else DEFAULT_CATEGORIES_DIR
        self.use_entry_points = use_entry_points
        self._categories: dict[str, CategoryInfo] = {}
        self._plugins: dict[tuple[str, str], PluginInfo] = {}
        self.errors: list[str] = []

    # -- discovery ---------------------------------------------------------------------------
    def discover(self) -> "Registry":
        self._categories, self._plugins, self.errors = {}, {}, []
        self._discover_categories()
        for cat_dir in _visible_dirs(self.plugins_dir):
            self._categories.setdefault(cat_dir.name, self._empty_category(cat_dir.name))
            for sub_dir in _visible_dirs(cat_dir):
                if (sub_dir / "plugin.py").is_file():
                    self._load_dir_plugin(cat_dir.name, sub_dir)
        if self.use_entry_points:
            self._load_entry_points()
        for (cat, sub) in self._plugins:
            self._categories[cat].plugins.append(sub)
        for c in self._categories.values():
            c.plugins.sort()
        return self

    def _in_package(self, root: Path) -> bool:
        return root.resolve() in (DEFAULT_PLUGINS_DIR, DEFAULT_CATEGORIES_DIR)

    def _empty_category(self, name: str) -> CategoryInfo:
        skill = self.categories_dir / name / "SKILL.md"
        return CategoryInfo(name=name, interface=None, skill_path=skill if skill.is_file() else None)

    def _discover_categories(self) -> None:
        for cat_dir in _visible_dirs(self.categories_dir):
            info = self._empty_category(cat_dir.name)
            iface_file = cat_dir / "interface.py"
            if iface_file.is_file():
                try:
                    mod = _load_module(iface_file, f"constellation.connectors.categories.{cat_dir.name}.interface",
                                       self._in_package(self.categories_dir))
                    found = [c for c in _classes_defined_in(mod, Category)]
                    if found:
                        info.interface = found[0]
                        info.methods = _public_methods(found[0])
                except Exception as exc:  # a broken interface must not hide other categories
                    self.errors.append(f"category {cat_dir.name}: cannot load interface: {exc!r}")
            self._categories[cat_dir.name] = info

    def _load_dir_plugin(self, category: str, sub_dir: Path) -> None:
        file = sub_dir / "plugin.py"
        dotted = f"constellation.connectors.plugins.{category}.{sub_dir.name}.plugin"
        try:
            mod = _load_module(file, dotted, self._in_package(self.plugins_dir))
        except Exception as exc:
            self.errors.append(f"{category}/{sub_dir.name}: import failed: {exc!r}")
            return
        classes = [c for c in _classes_defined_in(mod, SubtypePlugin) if not inspect.isabstract(c)]
        if len(classes) != 1:
            self.errors.append(f"{category}/{sub_dir.name}: expected exactly one concrete SubtypePlugin, found {len(classes)}")
            return
        self._register(classes[0], category, sub_dir.name, "directory", sub_dir)

    def _load_entry_points(self) -> None:
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                cls = ep.load()
                if not (inspect.isclass(cls) and issubclass(cls, SubtypePlugin)):
                    raise RegistryError("entry point is not a SubtypePlugin class")
                self._categories.setdefault(cls.category, self._empty_category(cls.category))
                self._register(cls, cls.category, cls.subtype, "entry_point", cls.plugin_dir())
            except Exception as exc:
                self.errors.append(f"entry point {ep.name}: {exc!r}")

    def _register(self, cls: type[SubtypePlugin], category: str, subtype: str, origin: str, plugin_dir: Path) -> None:
        where = f"{category}/{subtype}"
        if getattr(cls, "category", None) != category:
            self.errors.append(f"{where}: class.category {getattr(cls, 'category', None)!r} != {category!r}")
            return
        if getattr(cls, "subtype", None) != subtype:
            self.errors.append(f"{where}: class.subtype {getattr(cls, 'subtype', None)!r} != {subtype!r}")
            return
        iface = self._categories[category].interface
        if iface is not None and not issubclass(cls, iface):
            self.errors.append(f"{where}: does not implement {iface.__name__}")
            return
        if (category, subtype) in self._plugins:
            self.errors.append(f"{where}: duplicate plugin ignored ({origin})")
            return
        skill, scripts = plugin_dir / "SKILL.md", plugin_dir / "scripts"
        self._plugins[(category, subtype)] = PluginInfo(
            category, subtype, cls, plugin_dir,
            skill if skill.is_file() else None, scripts if scripts.is_dir() else None, origin)

    # -- data access -------------------------------------------------------------------------
    def categories(self) -> list[CategoryInfo]:
        return [self._categories[k] for k in sorted(self._categories)]

    def category(self, name: str) -> CategoryInfo:
        try:
            return self._categories[name]
        except KeyError:
            raise RegistryError(f"unknown category {name!r}") from None

    def plugins(self, category: str | None = None) -> list[PluginInfo]:
        return [p for k, p in sorted(self._plugins.items()) if category in (None, k[0])]

    def plugin(self, category: str, subtype: str) -> PluginInfo:
        try:
            return self._plugins[(category, subtype)]
        except KeyError:
            raise RegistryError(f"unknown plugin {category}/{subtype}") from None

    def instantiate(self, category: str, subtype: str, endpoint_ref: str) -> SubtypePlugin:
        return self.plugin(category, subtype).cls(endpoint_ref)


def discover(plugins_dir: Path | str | None = None, categories_dir: Path | str | None = None,
             use_entry_points: bool = True) -> Registry:
    return Registry(plugins_dir, categories_dir, use_entry_points).discover()


_default: Registry | None = None


def default_registry(refresh: bool = False) -> Registry:
    global _default
    if _default is None or refresh:
        _default = discover()
    return _default
