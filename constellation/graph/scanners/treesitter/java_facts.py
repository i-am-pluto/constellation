"""Facts of a Java file: classes, methods, imports, invocations and Spring routes."""

from __future__ import annotations

import re

import tree_sitter as ts

from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.syntax_nodes import descendants, line_of, string_value, text_of

_SPRING = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
           "PatchMapping": "PATCH", "DeleteMapping": "DELETE", "RequestMapping": "ANY"}
_TYPE_DECLARATIONS = ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration")


def extract_java(root: ts.Node, out: FileFacts) -> None:
    _visit(root, [], "", "", out)


def _visit(n: ts.Node, scope: list[str], prefix: str, caller: str, out: FileFacts) -> None:
    t = n.type
    if t in _TYPE_DECLARATIONS:
        _type_declaration(n, scope, prefix, caller, out)
        return
    if t in ("method_declaration", "constructor_declaration"):
        _method(n, scope, prefix, out)
        return
    if t == "import_declaration":
        out.imports.append({"module": text_of(n).removeprefix("import").removeprefix(" static").strip(" ;"),
                            "line": line_of(n)})
        return
    if t == "method_invocation":
        obj = text_of(n.child_by_field_name("object"))
        name = text_of(n.child_by_field_name("name"))
        out.calls.append({"caller": caller, "callee": f"{obj}.{name}" if obj else name, "line": line_of(n)})
    for c in n.children:
        _visit(c, scope, prefix, caller, out)


def _type_declaration(n: ts.Node, scope: list[str], prefix: str, caller: str, out: FileFacts) -> None:
    name = text_of(n.child_by_field_name("name"))
    out.symbols.append({"name": name, "qualname": ".".join(scope + [name]), "symbol_kind": "class",
                        "line": line_of(n)})
    for an, val, _ in _annotations(n):
        if an == "RequestMapping" and val is not None:
            prefix = val
    for c in n.children:
        _visit(c, scope + [name], prefix, caller, out)


def _method(n: ts.Node, scope: list[str], prefix: str, out: FileFacts) -> None:
    name = text_of(n.child_by_field_name("name"))
    qual = ".".join(scope + [name])
    out.symbols.append({"name": name, "qualname": qual, "symbol_kind": "method", "line": line_of(n)})
    for an, val, raw in _annotations(n):
        if an in _SPRING:
            _route(n, an, val, raw, prefix, qual, out)
    for c in n.children:
        _visit(c, scope, prefix, qual, out)


def _route(n: ts.Node, annotation: str, value: str | None, raw: str, prefix: str, handler: str,
           out: FileFacts) -> None:
    method = _SPRING[annotation]
    if annotation == "RequestMapping":
        m = re.search(r"RequestMethod\.(\w+)", raw)
        method = m.group(1) if m else "ANY"
    full = (prefix.rstrip("/") + "/" + (value or "").lstrip("/")).rstrip("/") or "/"
    out.routes.append({"method": method, "route": full, "handler": handler, "line": line_of(n)})


def _annotations(declaration: ts.Node) -> list[tuple[str, str | None, str]]:
    """(name, first string argument, source text) of each annotation in the declaration's modifiers."""
    mods = next((c for c in declaration.children if c.type == "modifiers"), None)
    res = []
    if mods is None:
        return res
    for a in mods.children:
        if a.type in ("annotation", "marker_annotation"):
            name = text_of(a.child_by_field_name("name"))
            res.append((name, _first_string(a.child_by_field_name("arguments")), text_of(a)))
    return res


def _first_string(args: ts.Node | None) -> str | None:
    if args is None:
        return None
    for sub in descendants(args):
        v = string_value(sub) if sub.type == "string_literal" else None
        if v is not None:
            return v
    return None
