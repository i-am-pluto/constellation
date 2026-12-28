"""Why a graph write is refused."""

from __future__ import annotations


class GraphValidationError(ValueError):
    """A node or edge type is unknown, an edge endpoint is missing, or the edge type does not join those node types."""
