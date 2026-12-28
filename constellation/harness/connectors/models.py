"""An edge from a node to a connector, as a run sees it."""

from __future__ import annotations

from pydantic import BaseModel


class ConnectorRef(BaseModel):
    edge_id: str
    edge_type: str
    source_type: str  # the node type the edge starts at
    category: str
    connector_id: str
    connector_name: str
    vendor_id: str | None = None
    account: str | None = None
    connection_info: str = ""
