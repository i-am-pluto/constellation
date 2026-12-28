"""Which language a file is, and the tree-sitter parser for it."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import tree_sitter as ts

EXT_LANG = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "tsx", ".java": "java", ".go": "go",
}


def _grammar(lang: str) -> Callable[[], object] | None:
    """The grammar function of a language; None for an unknown one. ImportError when not installed."""
    if lang == "python":
        import tree_sitter_python as m
        return m.language
    if lang == "javascript":
        import tree_sitter_javascript as m
        return m.language
    if lang in ("typescript", "tsx"):
        import tree_sitter_typescript as m
        return m.language_tsx if lang == "tsx" else m.language_typescript
    if lang == "java":
        import tree_sitter_java as m
        return m.language
    if lang == "go":
        import tree_sitter_go as m
        return m.language
    return None


@lru_cache(maxsize=None)
def parser_for(lang: str) -> ts.Parser | None:
    """Parser for a language, or None when its grammar package is not installed."""
    try:
        fn = _grammar(lang)
    except ImportError:
        return None
    return None if fn is None else ts.Parser(ts.Language(fn()))


def language_available(lang: str) -> bool:
    return parser_for(lang) is not None
