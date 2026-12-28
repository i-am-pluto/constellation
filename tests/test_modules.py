"""Module boundaries, as declared in the MODULE.md files and enforced here.

A module is a directory under ``constellation/`` or a single top-level ``.py``
file there. Directories carry their own MODULE.md::

    ## Exposes
    - `store.VendorStore` — what it is
    ## Uses
    - `graph`: `models.Node`, `service.GraphService`
    ## Owns
    - table `vendors`

``constellation/MODULE.md`` covers the top-level files: the same three sections
as ``###`` headings under one ``## <file name>`` heading each.

A symbol is named relative to its module (``store.VendorStore``; for a
top-level file just ``scrub``). A section with nothing in it says ``- none``.
"""
from __future__ import annotations

import ast
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pytest

# Importing this file must not import the package: the checks read the source.
PACKAGE = "constellation"
ROOT = Path(__file__).resolve().parents[1] / PACKAGE
SECTIONS = ("Exposes", "Uses", "Owns")


@dataclass
class Doc:
    exposes: set[str] = field(default_factory=set)
    uses: dict[str, set[str]] = field(default_factory=dict)
    tables: set[str] = field(default_factory=set)
    sections: set[str] = field(default_factory=set)


# -- reading the code ---------------------------------------------------------


def _module_dirs(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir() and any(p.rglob("*.py")))


def _top_files(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("*.py") if p.name != "__init__.py")


def modules(root: Path) -> set[str]:
    return {p.name for p in _module_dirs(root)} | {p.stem for p in _top_files(root)}


def _sources(root: Path):
    """``(module, dotted name, is package, path, tree)`` for every source file."""
    for path in sorted(root.rglob("*.py")):
        parts = list(path.relative_to(root).with_suffix("").parts)
        if parts == ["__init__"]:
            continue
        package = parts[-1] == "__init__"
        if package:
            parts.pop()
        yield parts[0], ".".join([root.name, *parts]), package, path, ast.parse(path.read_text(), str(path))


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _dotted(node: ast.AST) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]


def _defined_names(tree: ast.AST) -> set[str]:
    """Names a file itself defines, including ``self.x`` attributes."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
              and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
            names.add(node.attr)
    return names


class Code:
    """What the package really imports and reaches into."""

    def __init__(self, root: Path):
        self.modules = modules(root)
        files = list(_sources(root))
        self.dotted = {name for _, name, *_ in files} | {root.name}
        #: module -> target module -> symbol -> first place it is used
        self.uses: dict[str, dict[str, dict[str, str]]] = {m: defaultdict(dict) for m in self.modules}
        self.private: list[str] = []
        defined: dict[str, set[str]] = defaultdict(set)
        for module, _, _, _, tree in files:
            defined[module] |= _defined_names(tree)
        for module, name, package, path, tree in files:
            self._scan(root, module, name if package else name.rpartition(".")[0], path, tree, defined)

    def _use(self, module: str, dotted: str, where: str) -> None:
        """Record that ``module`` uses the thing at ``constellation.<...>``."""
        parts = dotted.split(".")[1:]
        if not parts or parts[0] == module or parts[0] not in self.modules:
            return
        target = parts[0]
        # A top-level file's symbols are bare; a directory's carry the submodule.
        symbol = ".".join(parts[1:]) or "*"
        self.uses[module][target].setdefault(symbol, where)
        for part in parts[1:]:
            if _is_private(part):
                self.private.append(f"{where}: {module} reaches private `{target}.{symbol}`")
                break

    def _scan(self, root, module, package, path, tree, defined) -> None:
        rel = path.relative_to(root.parent)
        aliases: dict[str, str] = {}  # local name -> imported module (dotted)
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Import):
                for item in node.names:
                    if item.name.split(".")[0] != root.name:
                        continue
                    if item.asname:
                        aliases[item.asname] = item.name
                    else:
                        aliases[item.name] = item.name
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parent = package.split(".")
                    parent = parent[: len(parent) - node.level + 1]
                    base = ".".join([*parent, base] if base else parent)
                if base.split(".")[0] != root.name:
                    continue
                for item in node.names:
                    full = f"{base}.{item.name}"
                    if full in self.dotted:
                        aliases[item.asname or item.name] = full
                    else:
                        self._use(module, full, where)

        # Attribute access through an imported module: `client.call_tool`.
        inner = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        reached: set[str] = set()
        for node in ast.walk(tree):
            if id(node) in inner or not isinstance(node, (ast.Attribute, ast.Name)):
                continue
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                continue  # a field or variable that happens to share the module's name
            chain = _dotted(node)
            if chain is None:
                continue
            for length in range(len(chain), 0, -1):
                local = ".".join(chain[:length])
                if local not in aliases:
                    continue
                target, rest = aliases[local], chain[length:]
                while rest and f"{target}.{rest[0]}" in self.dotted:
                    target, rest = f"{target}.{rest[0]}", rest[1:]
                self._use(module, ".".join([target, *rest[:1]]), f"{rel}:{node.lineno}")
                reached.add(local)
                break
        for local, target in aliases.items():
            if local not in reached:  # imported for its side effects, or unused
                self._use(module, target, str(rel))

        # `_name` on any other object, when only another module defines `_name`.
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Attribute) and _is_private(node.attr)):
                continue
            if isinstance(node.value, ast.Name) and (node.value.id in ("self", "cls") or node.value.id in aliases):
                continue
            owners = sorted(m for m, names in defined.items() if node.attr in names)
            if owners and module not in owners:
                self.private.append(
                    f"{rel}:{node.lineno}: {module} reaches private `{node.attr}` of {', '.join(owners)}")


def table_names(root: Path) -> set[str]:
    found: set[str] = set()
    for sql in (root / "graph" / "migrations").glob("*.sql"):
        text = re.sub(r"--[^\n]*", "", sql.read_text())
        found |= set(re.findall(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?(\w+)", text, re.I))
    return found


def sql_references(root: Path, tables: set[str]):
    """``(module, table, place)`` for every string that reads or writes a table.

    A file that imports ``sqlite3`` and not ``psycopg`` talks to somebody else's database (the code-graph
    adapter reads that tool's own ``nodes`` table), so its SQL is not about these tables.
    """
    if not tables:
        return
    names = "|".join(sorted(tables))
    pattern = (r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE|TRUNCATE|REFERENCES)\s+"
               rf"(?:IF\s+(?:NOT\s+)?EXISTS\s+|ONLY\s+)?(?:public\.)?\"?({names})\b")
    upper = re.compile(pattern)
    any_case = re.compile(pattern, re.I)
    statement = re.compile(r"^\s*(SELECT|INSERT|UPDATE|DELETE|WITH|TRUNCATE|ALTER)\b", re.I)
    for module, _, _, path, tree in _sources(root):
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        if "sqlite3" in imported and "psycopg" not in imported:
            continue
        docstrings = {
            id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
        }
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or id(node) in docstrings:
                continue
            regex = any_case if statement.match(node.value) else upper
            for match in regex.finditer(node.value):
                yield module, match.group(1).lower(), f"{path.relative_to(root.parent)}:{node.lineno}"


# -- reading the MODULE.md files ----------------------------------------------


def read_docs(root: Path) -> dict[str, Doc]:
    docs: dict[str, Doc] = {}
    for directory in _module_dirs(root):
        path = directory / "MODULE.md"
        if path.is_file():
            docs[directory.name] = Doc()
            _parse(path.read_text(), docs, directory.name)
    top = root / "MODULE.md"
    if top.is_file():
        _parse(top.read_text(), docs, None, {p.stem for p in _top_files(root)})
    return docs


def _parse(text: str, docs: dict[str, Doc], module: str | None, top_files: set[str] = frozenset()) -> None:
    section = None
    for line in text.splitlines():
        heading = re.match(r"(#+)\s+(.*?)\s*$", line)
        if heading:
            level, title = len(heading[1]), heading[2].strip("`")
            section = None
            if title in SECTIONS and module:
                section = title
                docs[module].sections.add(title)
            elif top_files and level == 2:
                module = title if title in top_files else None
                if module:
                    docs[module] = Doc()
            continue
        if not section or not line.startswith("- "):
            continue
        item, doc = line[2:], docs[module]
        if section == "Exposes" and (match := re.match(r"`([^`]+)`", item)):
            doc.exposes.add(match[1])
        elif section == "Uses" and (match := re.match(r"`(\w+)`:(.*)", item)):
            doc.uses.setdefault(match[1], set()).update(re.findall(r"`([^`]+)`", match[2]))
        elif section == "Owns" and (match := re.match(r"tables? (.*)", item)):
            doc.tables.update(re.findall(r"`(\w+)`", match[1].split("—")[0]))


# -- the rules ----------------------------------------------------------------


def missing_docs(root: Path) -> list[str]:
    docs = read_docs(root)
    errors = [f"{m}: no MODULE.md (or no section for it in {root.name}/MODULE.md)"
              for m in sorted(modules(root) - set(docs))]
    errors += [f"{m}: MODULE.md has no `{s}` section"
               for m, doc in sorted(docs.items()) for s in SECTIONS if s not in doc.sections]
    return errors


def undeclared_imports(root: Path) -> list[str]:
    docs, code = read_docs(root), Code(root)
    return [
        f"{where}: {module} imports `{symbol}` which {target}/MODULE.md does not expose"
        for module, targets in sorted(code.uses.items())
        for target, symbols in sorted(targets.items())
        for symbol, where in sorted(symbols.items())
        if symbol not in docs.get(target, Doc()).exposes
    ]


def stale_declarations(root: Path) -> list[str]:
    docs, code = read_docs(root), Code(root)
    errors: list[str] = []
    for module, doc in sorted(docs.items()):
        real = {(t, s) for t, symbols in code.uses.get(module, {}).items() for s in symbols}
        listed = {(t, s) for t, symbols in doc.uses.items() for s in symbols}
        errors += [f"{module}: uses `{t}.{s}` but does not list it under Uses" for t, s in sorted(real - listed)]
        errors += [f"{module}: lists `{t}.{s}` under Uses but does not use it" for t, s in sorted(listed - real)]
        used = {s for targets in code.uses.values() for s in targets.get(module, {})}
        errors += [f"{module}: exposes `{s}` but no other module imports it" for s in sorted(doc.exposes - used)]
    return errors


def table_violations(root: Path) -> list[str]:
    docs, tables = read_docs(root), table_names(root)
    owners = {t: sorted(m for m, d in docs.items() if t in d.tables) for t in tables}
    errors = [f"table `{t}` must have exactly one owner, has {o or 'none'}"
              for t, o in sorted(owners.items()) if len(o) != 1]
    errors += [f"{m}: owns table `{t}` which no migration creates"
               for m, d in sorted(docs.items()) for t in sorted(d.tables - tables)]
    errors += [f"{where}: {module} queries table `{table}` owned by {', '.join(owners[table]) or 'nobody'}"
               for module, table, where in sql_references(root, tables) if module not in owners[table]]
    return errors


def private_access(root: Path) -> list[str]:
    return sorted(set(Code(root).private))


def cycles(root: Path) -> list[str]:
    """One line per strongly connected group of modules."""
    graph = {m: set(targets) for m, targets in Code(root).uses.items()}

    def reachable(start: str) -> set[str]:
        seen: set[str] = set()
        stack = [start]
        while stack:
            for nxt in graph.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    reach = {m: reachable(m) for m in graph}
    groups = {tuple(sorted(n for n in reach[m] if m in reach[n])) for m in graph if m in reach[m]}
    return [
        "import cycle among " + ", ".join(group) + ": "
        + "; ".join(f"{a} -> {b}" for a in group for b in sorted(graph[a]) if b in group)
        for group in sorted(groups)
    ]


def _fail(errors: list[str]) -> None:
    assert not errors, "\n" + "\n".join(errors)


# -- this repository ----------------------------------------------------------

@pytest.fixture(scope="module")
def db_url():
    import psycopg

    from constellation.graph.migrate import run_migrations

    url = os.environ.get("GRAPH_TEST_DATABASE_URL",
                         "postgresql://postgres:constellation_test@127.0.0.1:55433/constellation_test")
    try:
        run_migrations(url)
    except psycopg.OperationalError as e:  # pragma: no cover
        pytest.skip(f"test Postgres not reachable: {e}")
    return url



def test_every_module_has_a_module_doc():
    _fail(missing_docs(ROOT))


def test_imports_are_exposed_by_their_owner():
    _fail(undeclared_imports(ROOT))


def test_module_docs_match_the_code():
    _fail(stale_declarations(ROOT))


def test_tables_are_only_queried_by_their_owner():
    _fail(table_violations(ROOT))


def test_no_private_access_across_modules():
    _fail(private_access(ROOT))


def test_module_imports_are_acyclic():
    _fail(cycles(ROOT))


def test_every_category_and_node_type_has_a_skill_and_subtypes_are_complete(db_url):
    import psycopg

    from constellation.graph.models import NodeType

    connectors = ROOT / "connectors"
    with psycopg.connect(db_url) as conn:  # the categories are data: the migrations' edge types
        categories = {r[0] for r in conn.execute("SELECT category FROM edge_types WHERE category IS NOT NULL")}
    errors = [f"connectors/{c}/SKILL.md is missing" for c in sorted(categories)
              if not (connectors / c / "SKILL.md").is_file()]
    errors += [f"connectors/nodes/{n.value}/SKILL.md is missing" for n in NodeType
               if not (connectors / "nodes" / n.value / "SKILL.md").is_file()]
    for category in sorted(p for p in connectors.iterdir() if p.is_dir() and p.name not in ("nodes", "__pycache__")):
        if category.name not in categories:
            errors.append(f"connectors/{category.name}/ is not an edge category")
        for folder in sorted(p for p in category.iterdir() if p.is_dir()):
            where = f"connectors/{category.name}/{folder.name}"
            if not (folder / "subtype.json").is_file():
                errors.append(f"{where}/subtype.json is missing")
                continue
            meta = json.loads((folder / "subtype.json").read_text())
            required = ["SKILL.md"]
            if meta.get("source") == "local":
                required += [".claude-plugin/plugin.json", ".mcp.json"]
            errors += [f"{where}/{name} is missing" for name in required if not (folder / name).is_file()]
            if meta.get("id") != folder.name:
                errors.append(f"{where}: subtype.json id is {meta.get('id')!r}")
            listed = meta.get("categories") or [None]
            if listed[0] != category.name or not set(listed) <= categories:
                errors.append(f"{where}: categories must be edge categories with {category.name!r} first")
    _fail(errors)


# -- the checker itself -------------------------------------------------------


def _package(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "pkg"
    for name, text in {"__init__.py": "", **files}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def _module_md(exposes: str = "- none", uses: str = "- none", owns: str = "- none") -> str:
    return f"# m\n\n## Exposes\n{exposes}\n\n## Uses\n{uses}\n\n## Owns\n{owns}\n"


def test_checker_reports_undeclared_and_stale_imports(tmp_path):
    root = _package(tmp_path, {
        "a/__init__.py": "",
        "a/thing.py": "X = 1\nY = 2\n",
        "a/MODULE.md": _module_md(exposes="- `thing.X` — x\n- `thing.Gone` — nobody wants it"),
        "b/__init__.py": "",
        "b/use.py": "def f():\n    from pkg.a import thing as t\n    return t.X + t.Y\n",
        "b/MODULE.md": _module_md(uses="- `a`: `thing.X`, `thing.Z`"),
    })
    assert undeclared_imports(root) == ["pkg/b/use.py:3: b imports `thing.Y` which a/MODULE.md does not expose"]
    assert stale_declarations(root) == [
        "a: exposes `thing.Gone` but no other module imports it",
        "b: uses `a.thing.Y` but does not list it under Uses",
        "b: lists `a.thing.Z` under Uses but does not use it",
    ]


def test_checker_reports_foreign_table_sql(tmp_path):
    root = _package(tmp_path, {
        "graph/__init__.py": "",
        "graph/migrations/001.sql": "CREATE TABLE IF NOT EXISTS nodes (id TEXT);\n",
        "graph/MODULE.md": _module_md(owns="- table `nodes` — the graph"),
        "graph/store.py": "Q = 'SELECT * FROM nodes'\n",
        "b/__init__.py": "",
        "b/use.py": '"""Reads FROM nodes."""\ndef f(x):\n    return f"update nodes set id = {x}"\nLABEL = "from nodes"\n',
        "b/other_db.py": "import sqlite3\nQ = 'SELECT * FROM nodes'\n",
        "b/MODULE.md": _module_md(),
    })
    assert table_violations(root) == ["pkg/b/use.py:3: b queries table `nodes` owned by graph"]


def test_checker_reports_cycles_through_function_level_imports(tmp_path):
    root = _package(tmp_path, {
        "a/__init__.py": "from pkg.b.y import Y\n",
        "b/__init__.py": "",
        "b/y.py": "Y = 1\ndef late():\n    import pkg.c\n    return pkg.c.Z\n",
        "c.py": "Z = 1\nfrom pkg import a\n",
    })
    assert cycles(root) == ["import cycle among a, b, c: a -> b; b -> c; c -> a"]


def test_checker_reports_private_access(tmp_path):
    root = _package(tmp_path, {
        "a/__init__.py": "",
        "a/x.py": "def _helper():\n    pass\nclass C:\n    def __init__(self):\n        self._pool = 1\n",
        "b/__init__.py": "",
        "b/use.py": "from pkg.a import x\nfrom pkg.a.x import _helper\ndef f(c):\n    x._helper()\n    return c._pool\n",
    })
    found = private_access(root)
    assert any("use.py:2: b reaches private `a.x._helper`" in e for e in found)
    assert any("b reaches private `_pool` of a" in e for e in found)


def test_a_field_sharing_a_module_name_is_not_a_use(tmp_path):
    root = _package(tmp_path, {
        "a/__init__.py": "",
        "a/catalog.py": "X = 1\n",
        "b/__init__.py": "",
        "b/use.py": "from pkg.a import catalog\nclass Body:\n    catalog: str | None = None\nY = catalog.X\n",
    })
    assert Code(root).uses["b"] == {"a": {"catalog.X": "pkg/b/use.py:4"}}


def test_checker_reports_missing_module_docs(tmp_path):
    root = _package(tmp_path, {
        "a/__init__.py": "",
        "solo.py": "",
        "other.py": "",
        "MODULE.md": "## other\n### Exposes\n- none\n### Uses\n- none\n",
    })
    assert missing_docs(root) == [
        "a: no MODULE.md (or no section for it in pkg/MODULE.md)",
        "solo: no MODULE.md (or no section for it in pkg/MODULE.md)",
        "other: MODULE.md has no `Owns` section",
    ]
