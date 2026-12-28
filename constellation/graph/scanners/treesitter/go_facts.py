"""Facts of a Go file: functions, methods, types, imports, calls, routes and HTTP client calls."""

from __future__ import annotations

import re

import tree_sitter as ts

from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.syntax_nodes import HTTP_METHODS, line_of, string_value, text_of


def extract_go(root: ts.Node, out: FileFacts) -> None:
    _visit(root, "", out)


def _visit(n: ts.Node, caller: str, out: FileFacts) -> None:
    t = n.type
    if t == "function_declaration":
        caller = _function(n, out)
    elif t == "method_declaration":
        caller = _method(n, out)
    elif t == "type_spec":
        name = text_of(n.child_by_field_name("name"))
        out.symbols.append({"name": name, "qualname": name, "symbol_kind": "class", "line": line_of(n)})
    elif t == "import_spec":
        out.imports.append({"module": string_value(n.child_by_field_name("path")) or "", "line": line_of(n)})
    elif t == "call_expression":
        _call(n, caller, out)
    for c in n.children:
        _visit(c, caller, out)


def _function(n: ts.Node, out: FileFacts) -> str:
    name = text_of(n.child_by_field_name("name"))
    out.symbols.append({"name": name, "qualname": name, "symbol_kind": "function", "line": line_of(n)})
    return name


def _method(n: ts.Node, out: FileFacts) -> str:
    name = text_of(n.child_by_field_name("name"))
    recv = re.sub(r"[^\w]", " ", text_of(n.child_by_field_name("receiver"))).split()
    qual = f"{recv[-1]}.{name}" if recv else name
    out.symbols.append({"name": name, "qualname": qual, "symbol_kind": "method", "line": line_of(n)})
    return qual


def _call(n: ts.Node, caller: str, out: FileFacts) -> None:
    fn = n.child_by_field_name("function")
    callee = text_of(fn)
    args_node = n.child_by_field_name("arguments")
    args = args_node.named_children if args_node is not None else []
    out.calls.append({"caller": caller, "callee": callee, "line": line_of(n)})
    if fn is not None and fn.type == "selector_expression" and args:
        _http_use(n, fn, args, caller, out)


def _http_use(n: ts.Node, fn: ts.Node, args: list[ts.Node], caller: str, out: FileFacts) -> None:
    """`x.Verb("...")`: an `http` client call, or a route registration."""
    recv = text_of(fn.child_by_field_name("operand")).lower()
    meth = text_of(fn.child_by_field_name("field"))
    first = string_value(args[0])
    if first is None:
        return
    if recv == "http" and meth.lower() in HTTP_METHODS:
        out.http_calls.append({"method": meth.upper(), "url": first, "line": line_of(n), "caller": caller})
        return
    if recv == "http" and meth in ("HandleFunc", "Handle") and first.startswith("/"):
        method = "ANY"
    elif meth in ("GET", "POST", "PUT", "PATCH", "DELETE") and first.startswith("/"):
        method = meth
    else:
        return
    out.routes.append({"method": method, "route": first, "handler": text_of(args[-1]), "line": line_of(n)})
