"""Facts of a JavaScript/TypeScript file: definitions, imports, calls, server routes and HTTP calls."""

from __future__ import annotations

import re

import tree_sitter as ts

from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.syntax_nodes import HTTP_METHODS, line_of, string_value, text_of

_DEFINITION_TYPES = ("function_declaration", "generator_function_declaration", "class_declaration",
                     "abstract_class_declaration", "method_definition")
_FUNCTION_VALUES = ("arrow_function", "function_expression", "function")
_CLIENT_RECEIVERS = ("axios", "api", "http", "client", "httpclient", "ky")
_SERVER_RECEIVERS = ("app", "router", "server", "fastify")


def extract_javascript(root: ts.Node, out: FileFacts) -> None:
    _visit(root, [], False, out)


def _visit(n: ts.Node, scope: list[str], in_class: bool, out: FileFacts) -> None:
    t = n.type
    if t in _DEFINITION_TYPES:
        name = text_of(n.child_by_field_name("name"))
        if name:
            _definition(n, name, scope, out)
            return
    if t == "variable_declarator":
        val = n.child_by_field_name("value")
        name = text_of(n.child_by_field_name("name"))
        if val is not None and val.type in _FUNCTION_VALUES and name:
            _add_symbol(n, name, "function", scope, out)
            _visit(val, scope + [name], False, out)
            return
    if t == "import_statement":
        src = string_value(n.child_by_field_name("source"))
        if src:
            out.imports.append({"module": src, "line": line_of(n)})
        return
    if t == "call_expression":
        _call(n, ".".join(scope), out)
    for c in n.children:
        _visit(c, scope, in_class, out)


def _add_symbol(n: ts.Node, name: str, kind: str, scope: list[str], out: FileFacts) -> None:
    out.symbols.append({"name": name, "qualname": ".".join(scope + [name]), "symbol_kind": kind,
                        "line": line_of(n)})


def _definition(n: ts.Node, name: str, scope: list[str], out: FileFacts) -> None:
    is_class = "class" in n.type
    kind = "class" if is_class else ("method" if n.type == "method_definition" else "function")
    _add_symbol(n, name, kind, scope, out)
    for c in n.children:
        _visit(c, scope + [name], is_class, out)


def _call(n: ts.Node, caller: str, out: FileFacts) -> None:
    fn = n.child_by_field_name("function")
    args_node = n.child_by_field_name("arguments")
    args = [c for c in args_node.named_children if c.type != "comment"] if args_node is not None else []
    callee = text_of(fn)
    if callee == "require" and args:
        mod = string_value(args[0])
        if mod:
            out.imports.append({"module": mod, "line": line_of(n)})
        return
    if not callee or len(callee) > 120:
        return
    out.calls.append({"caller": caller, "callee": callee, "line": line_of(n)})
    first = string_value(args[0]) if args else None
    if callee == "fetch" and first is not None:
        out.http_calls.append({"method": _fetch_method(args), "url": first, "line": line_of(n), "caller": caller})
    elif fn is not None and fn.type == "member_expression" and first is not None:
        _member_call(n, fn, args, first, caller, out)


def _fetch_method(args: list[ts.Node]) -> str:
    if len(args) <= 1:
        return "GET"
    m = re.search(r"method\s*:\s*[\"'`](\w+)", text_of(args[1]))
    return m.group(1).upper() if m else "GET"


def _member_call(n: ts.Node, fn: ts.Node, args: list[ts.Node], first: str, caller: str, out: FileFacts) -> None:
    """`receiver.verb(url)`: an HTTP client call, or a server route definition."""
    recv = text_of(fn.child_by_field_name("object")).split(".")[-1].lower()
    meth = text_of(fn.child_by_field_name("property")).lower()
    if meth not in HTTP_METHODS:
        return
    if recv in _CLIENT_RECEIVERS:
        out.http_calls.append({"method": meth.upper(), "url": first, "line": line_of(n), "caller": caller})
    elif recv in _SERVER_RECEIVERS and first.startswith("/"):
        handler = text_of(args[-1]) if len(args) > 1 and args[-1].type == "identifier" else ""
        out.routes.append({"method": meth.upper(), "route": first, "handler": handler, "line": line_of(n)})
