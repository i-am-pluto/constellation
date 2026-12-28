"""Reading tree-sitter nodes: their text, line, literal string value and descendants."""

from __future__ import annotations

from collections.abc import Iterator

import tree_sitter as ts

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

_STRING_TYPES = ("string", "string_literal", "interpreted_string_literal", "raw_string_literal", "template_string")
_CONTENT_TYPES = ("string_content", "string_fragment", "string_literal_content",
                  "interpreted_string_literal_content", "raw_string_literal_content", "escape_sequence")


def text_of(n: ts.Node | None) -> str:
    return n.text.decode("utf-8", "replace") if n is not None else ""


def line_of(n: ts.Node) -> int:
    return n.start_point[0] + 1


def _literal_value(n: ts.Node) -> str:
    out = []
    for c in n.children:
        if c.type in _CONTENT_TYPES:
            out.append(text_of(c))
        elif c.type in ("interpolation", "template_substitution"):
            out.append("{}")
    if out or n.child_count <= 2:
        return "".join(out)
    return text_of(n).strip("`\"'")


def _concatenation_value(n: ts.Node) -> str | None:
    """A `+` with one literal side keeps it and puts '{}' for the other."""
    left = string_value(n.child_by_field_name("left"))
    right = string_value(n.child_by_field_name("right"))
    if left is None and right is None:
        return None
    return ("{}" if left is None else left) + ("{}" if right is None else right)


def string_value(n: ts.Node | None) -> str | None:
    """Literal string value (template/f-strings: interpolations become '{}'); None if not a string."""
    if n is None:
        return None
    if n.type in _STRING_TYPES:
        return _literal_value(n)
    if n.type == "binary_expression" or n.type == "binary_operator":
        return _concatenation_value(n)
    return None


def descendants(n: ts.Node) -> Iterator[ts.Node]:
    """The node and everything under it, in source order."""
    stack = [n]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(reversed(cur.children))
