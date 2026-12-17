"""Per-file tree-sitter extraction: symbols, imports, calls, HTTP routes, HTTP client calls.

Pure functions over source text; no graph or repo knowledge. Returns plain dicts (`RawFact`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import tree_sitter as ts

EXT_LANG = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "tsx", ".java": "java", ".go": "go",
}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


@lru_cache(maxsize=None)
def _parser(lang: str) -> ts.Parser | None:
    """Parser for a language, or None when its grammar package is not installed."""
    try:
        if lang == "python":
            import tree_sitter_python as m
            fn = m.language
        elif lang == "javascript":
            import tree_sitter_javascript as m
            fn = m.language
        elif lang in ("typescript", "tsx"):
            import tree_sitter_typescript as m
            fn = m.language_tsx if lang == "tsx" else m.language_typescript
        elif lang == "java":
            import tree_sitter_java as m
            fn = m.language
        elif lang == "go":
            import tree_sitter_go as m
            fn = m.language
        else:
            return None
    except ImportError:
        return None
    return ts.Parser(ts.Language(fn()))


def language_available(lang: str) -> bool:
    return _parser(lang) is not None


@dataclass
class FileFacts:
    symbols: list[dict[str, Any]] = field(default_factory=list)  # name, qualname, symbol_kind, line
    imports: list[dict[str, Any]] = field(default_factory=list)  # module, line
    calls: list[dict[str, Any]] = field(default_factory=list)  # caller, callee, line
    routes: list[dict[str, Any]] = field(default_factory=list)  # method, route, handler, line
    http_calls: list[dict[str, Any]] = field(default_factory=list)  # method, url, line, caller


def _text(n: ts.Node | None) -> str:
    return n.text.decode("utf-8", "replace") if n is not None else ""


def _line(n: ts.Node) -> int:
    return n.start_point[0] + 1


def _str_value(n: ts.Node | None) -> str | None:
    """Literal string value (template/f-strings: interpolations become '{}'); None if not a string."""
    if n is None:
        return None
    t = n.type
    if t in ("string", "string_literal", "interpreted_string_literal", "raw_string_literal", "template_string"):
        out = []
        for c in n.children:
            if c.type in ("string_content", "string_fragment", "string_literal_content",
                          "interpreted_string_literal_content", "raw_string_literal_content", "escape_sequence"):
                out.append(_text(c))
            elif c.type in ("interpolation", "template_substitution"):
                out.append("{}")
        if out or n.child_count <= 2:
            return "".join(out)
        txt = _text(n)
        return txt.strip("`\"'")
    if t == "binary_expression" or t == "binary_operator":
        left = _str_value(n.child_by_field_name("left"))
        right = _str_value(n.child_by_field_name("right"))
        if left is not None and right is None:
            return left + "{}"
        if left is None and right is not None:
            return "{}" + right
        if left is not None and right is not None:
            return left + right
    return None


def _walk(n: ts.Node):
    stack = [n]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(reversed(cur.children))


# ---------------------------------------------------------------- python

def _py_args(call: ts.Node) -> list[ts.Node]:
    a = call.child_by_field_name("arguments")
    return [c for c in a.named_children if c.type != "comment"] if a is not None else []


def _py_kwarg(args: list[ts.Node], name: str) -> ts.Node | None:
    for a in args:
        if a.type == "keyword_argument" and _text(a.child_by_field_name("name")) == name:
            return a.child_by_field_name("value")
    return None


def _extract_python(root: ts.Node, out: FileFacts) -> None:
    def visit(n: ts.Node, scope: list[str], cls: bool, decorators: list[ts.Node]) -> None:
        t = n.type
        if t == "decorated_definition":
            decs = [c for c in n.children if c.type == "decorator"]
            for c in n.children:
                if c.type in ("function_definition", "class_definition"):
                    visit(c, scope, cls, decs)
            return
        if t in ("function_definition", "class_definition"):
            name = _text(n.child_by_field_name("name"))
            qual = ".".join(scope + [name])
            kind = "class" if t == "class_definition" else ("method" if cls else "function")
            out.symbols.append({"name": name, "qualname": qual, "symbol_kind": kind, "line": _line(n)})
            for d in decorators:
                _py_route(d, qual, out)
            for c in n.child_by_field_name("body").children if n.child_by_field_name("body") else []:
                visit(c, scope + [name], t == "class_definition", [])
            return
        if t == "import_statement":
            for c in n.named_children:
                mod = c.child_by_field_name("name") if c.type == "aliased_import" else c
                out.imports.append({"module": _text(mod), "line": _line(n)})
            return
        if t == "import_from_statement":
            mod = _text(n.child_by_field_name("module_name"))
            out.imports.append({"module": mod, "line": _line(n)})
            return
        if t == "call":
            _py_call(n, ".".join(scope), out)
        for c in n.children:
            visit(c, scope, cls and t == "block", [])

    visit(root, [], False, [])


def _py_route(dec: ts.Node, handler: str, out: FileFacts) -> None:
    call = next((c for c in dec.named_children if c.type == "call"), None)
    if call is None:
        return
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "attribute":
        return
    attr = _text(fn.child_by_field_name("attribute")).lower()
    args = _py_args(call)
    path = _str_value(args[0]) if args and args[0].type != "keyword_argument" else _str_value(_py_kwarg(args, "path"))
    if path is None:
        return
    if attr in HTTP_METHODS:
        out.routes.append({"method": attr.upper(), "route": path, "handler": handler, "line": _line(dec)})
    elif attr == "route":
        methods_node = _py_kwarg(args, "methods")
        methods = [m.upper() for m in re.findall(r"[\"'](\w+)[\"']", _text(methods_node))] or ["GET"]
        for m in methods:
            out.routes.append({"method": m, "route": path, "handler": handler, "line": _line(dec)})


_PY_HTTP_RECV = {"requests", "httpx", "session", "client", "aiohttp"}


def _py_call(n: ts.Node, caller: str, out: FileFacts) -> None:
    fn = n.child_by_field_name("function")
    callee = _text(fn)
    if not callee:
        return
    out.calls.append({"caller": caller, "callee": callee, "line": _line(n)})
    if fn.type == "attribute":
        recv = _text(fn.child_by_field_name("object")).split(".")[-1].lower()
        meth = _text(fn.child_by_field_name("attribute")).lower()
        args = _py_args(n)
        if recv in _PY_HTTP_RECV and meth in HTTP_METHODS and args:
            url = _str_value(args[0])
            if url is not None:
                out.http_calls.append({"method": meth.upper(), "url": url, "line": _line(n), "caller": caller})


# ---------------------------------------------------------------- javascript / typescript

def _extract_js(root: ts.Node, out: FileFacts) -> None:
    def visit(n: ts.Node, scope: list[str], in_class: bool) -> None:
        t = n.type
        if t in ("function_declaration", "generator_function_declaration", "class_declaration",
                 "abstract_class_declaration", "method_definition"):
            name = _text(n.child_by_field_name("name"))
            if name:
                kind = "class" if "class" in t else ("method" if t == "method_definition" else "function")
                out.symbols.append({"name": name, "qualname": ".".join(scope + [name]),
                                    "symbol_kind": kind, "line": _line(n)})
                for c in n.children:
                    visit(c, scope + [name], "class" in t)
                return
        if t == "variable_declarator":
            val = n.child_by_field_name("value")
            name = _text(n.child_by_field_name("name"))
            if val is not None and val.type in ("arrow_function", "function_expression", "function") and name:
                out.symbols.append({"name": name, "qualname": ".".join(scope + [name]),
                                    "symbol_kind": "function", "line": _line(n)})
                visit(val, scope + [name], False)
                return
        if t == "import_statement":
            src = _str_value(n.child_by_field_name("source"))
            if src:
                out.imports.append({"module": src, "line": _line(n)})
            return
        if t == "call_expression":
            _js_call(n, ".".join(scope), out)
        for c in n.children:
            visit(c, scope, in_class)

    visit(root, [], False)


def _js_call(n: ts.Node, caller: str, out: FileFacts) -> None:
    fn = n.child_by_field_name("function")
    args_node = n.child_by_field_name("arguments")
    args = [c for c in args_node.named_children if c.type != "comment"] if args_node is not None else []
    callee = _text(fn)
    if callee == "require" and args:
        mod = _str_value(args[0])
        if mod:
            out.imports.append({"module": mod, "line": _line(n)})
        return
    if not callee or len(callee) > 120:
        return
    out.calls.append({"caller": caller, "callee": callee, "line": _line(n)})
    first = _str_value(args[0]) if args else None
    if callee == "fetch" and first is not None:
        method = "GET"
        if len(args) > 1:
            m = re.search(r"method\s*:\s*[\"'`](\w+)", _text(args[1]))
            method = m.group(1).upper() if m else "GET"
        out.http_calls.append({"method": method, "url": first, "line": _line(n), "caller": caller})
    elif fn is not None and fn.type == "member_expression":
        recv = _text(fn.child_by_field_name("object")).split(".")[-1].lower()
        meth = _text(fn.child_by_field_name("property")).lower()
        if meth in HTTP_METHODS and first is not None:
            if recv in ("axios", "api", "http", "client", "httpclient", "ky"):
                out.http_calls.append({"method": meth.upper(), "url": first, "line": _line(n), "caller": caller})
            elif recv in ("app", "router", "server", "fastify") and first.startswith("/"):
                handler = _text(args[-1]) if len(args) > 1 and args[-1].type == "identifier" else ""
                out.routes.append({"method": meth.upper(), "route": first, "handler": handler, "line": _line(n)})


# ---------------------------------------------------------------- java

_SPRING = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
           "PatchMapping": "PATCH", "DeleteMapping": "DELETE", "RequestMapping": "ANY"}


def _java_ann(mods: ts.Node | None) -> list[tuple[str, str | None, str]]:
    res = []
    if mods is None:
        return res
    for a in mods.children:
        if a.type in ("annotation", "marker_annotation"):
            name = _text(a.child_by_field_name("name"))
            args = a.child_by_field_name("arguments")
            val = None
            if args is not None:
                for sub in _walk(args):
                    v = _str_value(sub) if sub.type == "string_literal" else None
                    if v is not None:
                        val = v
                        break
            res.append((name, val, _text(a)))
    return res


def _extract_java(root: ts.Node, out: FileFacts) -> None:
    def visit(n: ts.Node, scope: list[str], prefix: str, caller: str) -> None:
        t = n.type
        if t in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
            name = _text(n.child_by_field_name("name"))
            out.symbols.append({"name": name, "qualname": ".".join(scope + [name]),
                                "symbol_kind": "class", "line": _line(n)})
            pre = prefix
            for an, val, _ in _java_ann(next((c for c in n.children if c.type == "modifiers"), None)):
                if an == "RequestMapping" and val is not None:
                    pre = val
            for c in n.children:
                visit(c, scope + [name], pre, caller)
            return
        if t in ("method_declaration", "constructor_declaration"):
            name = _text(n.child_by_field_name("name"))
            qual = ".".join(scope + [name])
            out.symbols.append({"name": name, "qualname": qual, "symbol_kind": "method", "line": _line(n)})
            for an, val, raw in _java_ann(next((c for c in n.children if c.type == "modifiers"), None)):
                if an in _SPRING:
                    method = _SPRING[an]
                    if an == "RequestMapping":
                        m = re.search(r"RequestMethod\.(\w+)", raw)
                        method = m.group(1) if m else "ANY"
                    full = (prefix.rstrip("/") + "/" + (val or "").lstrip("/")).rstrip("/") or "/"
                    out.routes.append({"method": method, "route": full, "handler": qual, "line": _line(n)})
            for c in n.children:
                visit(c, scope, prefix, qual)
            return
        if t == "import_declaration":
            out.imports.append({"module": _text(n).removeprefix("import").removeprefix(" static").strip(" ;"),
                                "line": _line(n)})
            return
        if t == "method_invocation":
            obj = _text(n.child_by_field_name("object"))
            name = _text(n.child_by_field_name("name"))
            out.calls.append({"caller": caller, "callee": f"{obj}.{name}" if obj else name, "line": _line(n)})
        for c in n.children:
            visit(c, scope, prefix, caller)

    visit(root, [], "", "")


# ---------------------------------------------------------------- go

def _extract_go(root: ts.Node, out: FileFacts) -> None:
    def visit(n: ts.Node, caller: str) -> None:
        t = n.type
        if t == "function_declaration":
            name = _text(n.child_by_field_name("name"))
            out.symbols.append({"name": name, "qualname": name, "symbol_kind": "function", "line": _line(n)})
            caller = name
        elif t == "method_declaration":
            name = _text(n.child_by_field_name("name"))
            recv = re.sub(r"[^\w]", " ", _text(n.child_by_field_name("receiver"))).split()
            qual = f"{recv[-1]}.{name}" if recv else name
            out.symbols.append({"name": name, "qualname": qual, "symbol_kind": "method", "line": _line(n)})
            caller = qual
        elif t == "type_spec":
            name = _text(n.child_by_field_name("name"))
            out.symbols.append({"name": name, "qualname": name, "symbol_kind": "class", "line": _line(n)})
        elif t == "import_spec":
            out.imports.append({"module": _str_value(n.child_by_field_name("path")) or "", "line": _line(n)})
        elif t == "call_expression":
            fn = n.child_by_field_name("function")
            callee = _text(fn)
            args_node = n.child_by_field_name("arguments")
            args = args_node.named_children if args_node is not None else []
            out.calls.append({"caller": caller, "callee": callee, "line": _line(n)})
            if fn is not None and fn.type == "selector_expression" and args:
                recv = _text(fn.child_by_field_name("operand")).lower()
                meth = _text(fn.child_by_field_name("field"))
                first = _str_value(args[0])
                if first is not None:
                    if recv == "http" and meth.lower() in HTTP_METHODS:
                        out.http_calls.append({"method": meth.upper(), "url": first, "line": _line(n), "caller": caller})
                    elif recv == "http" and meth in ("HandleFunc", "Handle") and first.startswith("/"):
                        out.routes.append({"method": "ANY", "route": first,
                                           "handler": _text(args[-1]), "line": _line(n)})
                    elif meth in ("GET", "POST", "PUT", "PATCH", "DELETE") and first.startswith("/"):
                        out.routes.append({"method": meth, "route": first,
                                           "handler": _text(args[-1]), "line": _line(n)})
        for c in n.children:
            visit(c, caller)

    visit(root, "")


_EXTRACTORS = {
    "python": _extract_python, "javascript": _extract_js, "typescript": _extract_js, "tsx": _extract_js,
    "java": _extract_java, "go": _extract_go,
}


def extract_file(lang: str, source: bytes) -> FileFacts | None:
    """Parse `source`; None when the grammar is unavailable."""
    parser = _parser(lang)
    if parser is None:
        return None
    tree = parser.parse(source)
    out = FileFacts()
    _EXTRACTORS[lang](tree.root_node, out)
    return out
