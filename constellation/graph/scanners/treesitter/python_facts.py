"""Facts of a Python file: definitions, imports, calls, decorator routes and HTTP client calls."""

from __future__ import annotations

import re

import tree_sitter as ts

from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.syntax_nodes import HTTP_METHODS, line_of, string_value, text_of

_HTTP_RECEIVERS = {"requests", "httpx", "session", "client", "aiohttp"}


def extract_python(root: ts.Node, out: FileFacts) -> None:
    _visit(root, [], False, [], out)


def _visit(n: ts.Node, scope: list[str], cls: bool, decorators: list[ts.Node], out: FileFacts) -> None:
    t = n.type
    if t == "decorated_definition":
        decs = [c for c in n.children if c.type == "decorator"]
        for c in n.children:
            if c.type in ("function_definition", "class_definition"):
                _visit(c, scope, cls, decs, out)
        return
    if t in ("function_definition", "class_definition"):
        _definition(n, scope, cls, decorators, out)
        return
    if t in ("import_statement", "import_from_statement"):
        _import(n, out)
        return
    if t == "call":
        _call(n, ".".join(scope), out)
    for c in n.children:
        _visit(c, scope, cls and t == "block", [], out)


def _definition(n: ts.Node, scope: list[str], cls: bool, decorators: list[ts.Node], out: FileFacts) -> None:
    is_class = n.type == "class_definition"
    name = text_of(n.child_by_field_name("name"))
    qual = ".".join(scope + [name])
    kind = "class" if is_class else ("method" if cls else "function")
    out.symbols.append({"name": name, "qualname": qual, "symbol_kind": kind, "line": line_of(n)})
    for d in decorators:
        _route(d, qual, out)
    for c in n.child_by_field_name("body").children if n.child_by_field_name("body") else []:
        _visit(c, scope + [name], is_class, [], out)


def _import(n: ts.Node, out: FileFacts) -> None:
    if n.type == "import_from_statement":
        out.imports.append({"module": text_of(n.child_by_field_name("module_name")), "line": line_of(n)})
        return
    for c in n.named_children:
        mod = c.child_by_field_name("name") if c.type == "aliased_import" else c
        out.imports.append({"module": text_of(mod), "line": line_of(n)})


def _arguments(call: ts.Node) -> list[ts.Node]:
    a = call.child_by_field_name("arguments")
    return [c for c in a.named_children if c.type != "comment"] if a is not None else []


def _keyword_argument(args: list[ts.Node], name: str) -> ts.Node | None:
    for a in args:
        if a.type == "keyword_argument" and text_of(a.child_by_field_name("name")) == name:
            return a.child_by_field_name("value")
    return None


def _route(dec: ts.Node, handler: str, out: FileFacts) -> None:
    call = next((c for c in dec.named_children if c.type == "call"), None)
    if call is None:
        return
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "attribute":
        return
    attr = text_of(fn.child_by_field_name("attribute")).lower()
    args = _arguments(call)
    path = (string_value(args[0]) if args and args[0].type != "keyword_argument"
            else string_value(_keyword_argument(args, "path")))
    if path is None:
        return
    if attr in HTTP_METHODS:
        methods = [attr.upper()]
    elif attr == "route":
        methods_node = _keyword_argument(args, "methods")
        methods = [m.upper() for m in re.findall(r"[\"'](\w+)[\"']", text_of(methods_node))] or ["GET"]
    else:
        return
    for m in methods:
        out.routes.append({"method": m, "route": path, "handler": handler, "line": line_of(dec)})


def _call(n: ts.Node, caller: str, out: FileFacts) -> None:
    fn = n.child_by_field_name("function")
    callee = text_of(fn)
    if not callee:
        return
    out.calls.append({"caller": caller, "callee": callee, "line": line_of(n)})
    if fn.type == "attribute":
        _http_call(n, fn, caller, out)


def _http_call(n: ts.Node, fn: ts.Node, caller: str, out: FileFacts) -> None:
    recv = text_of(fn.child_by_field_name("object")).split(".")[-1].lower()
    meth = text_of(fn.child_by_field_name("attribute")).lower()
    args = _arguments(n)
    if recv in _HTTP_RECEIVERS and meth in HTTP_METHODS and args:
        url = string_value(args[0])
        if url is not None:
            out.http_calls.append({"method": meth.upper(), "url": url, "line": line_of(n), "caller": caller})
