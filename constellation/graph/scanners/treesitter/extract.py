"""Per-file tree-sitter extraction: symbols, imports, calls, HTTP routes, HTTP client calls.

Pure functions over source text; no graph or repo knowledge. One `<language>_facts` module per language.
"""

from __future__ import annotations

from constellation.graph.scanners.treesitter.go_facts import extract_go
from constellation.graph.scanners.treesitter.grammars import parser_for
from constellation.graph.scanners.treesitter.java_facts import extract_java
from constellation.graph.scanners.treesitter.javascript_facts import extract_javascript
from constellation.graph.scanners.treesitter.models import FileFacts
from constellation.graph.scanners.treesitter.python_facts import extract_python

_EXTRACTORS = {
    "python": extract_python, "javascript": extract_javascript, "typescript": extract_javascript,
    "tsx": extract_javascript, "java": extract_java, "go": extract_go,
}


def extract_file(lang: str, source: bytes) -> FileFacts | None:
    """Parse `source`; None when the grammar is unavailable."""
    parser = parser_for(lang)
    if parser is None:
        return None
    tree = parser.parse(source)
    out = FileFacts()
    _EXTRACTORS[lang](tree.root_node, out)
    return out
