"""Postgres persistence for the graph. SQL only: the merge rules live in service.py.

Every write also appends a graph_events row in the same transaction, so the history of a fact is complete.
The queries are grouped by table in the `*_rows.py` files; `PostgresGraphStore` is all of them together.
"""

from __future__ import annotations

from constellation.graph.model.code_fact_rows import CodeFactRows
from constellation.graph.model.edge_rows import EdgeRows
from constellation.graph.model.event_rows import EventRows
from constellation.graph.model.traversal_rows import TraversalRows
from constellation.graph.model.type_rows import TypeRows


class PostgresGraphStore(TraversalRows, EdgeRows, TypeRows, CodeFactRows, EventRows):
    pass
