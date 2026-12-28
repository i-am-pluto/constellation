"""SQL for the type tables: which node types, edge types and end pairs exist."""

from __future__ import annotations

from constellation.graph.model.models import EdgeTypeInfo, TypeRegistry
from constellation.graph.model.store_connection import GraphConnection


class TypeRows(GraphConnection):
    def node_type_names(self) -> set[str]:
        with self.connect() as conn:
            return {r["name"] for r in conn.execute("SELECT name FROM node_types")}

    def type_registry(self) -> TypeRegistry:
        with self.connect() as conn:
            node_types = [r["name"] for r in conn.execute("SELECT name FROM node_types ORDER BY name")]
            pairs: dict[str, list[tuple[str, str]]] = {}
            for r in conn.execute("SELECT * FROM edge_type_pairs ORDER BY edge_type, src_type, dst_type"):
                pairs.setdefault(r["edge_type"], []).append((r["src_type"], r["dst_type"]))
            edge_types = [EdgeTypeInfo(name=r["name"], category=r["category"], description=r["description"],
                                       pairs=pairs.get(r["name"], []))
                          for r in conn.execute("SELECT * FROM edge_types ORDER BY name")]
        return TypeRegistry(node_types=node_types, edge_types=edge_types)

    def edge_type_exists(self, edge_type: str) -> bool:
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM edge_types WHERE name=%s", (edge_type,)).fetchone() is not None

    def edge_pair_allowed(self, edge_type: str, src_type: str, dst_type: str) -> bool:
        with self.connect() as conn:
            return conn.execute(
                "SELECT 1 FROM edge_type_pairs WHERE edge_type=%s AND src_type=%s AND dst_type=%s",
                (edge_type, src_type, dst_type),
            ).fetchone() is not None
