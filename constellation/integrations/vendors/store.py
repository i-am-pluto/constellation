"""VendorStore: vendors in Postgres (table `vendors`)."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from constellation.integrations.vendors.exceptions import VendorExists, VendorNotFound
from constellation.integrations.vendors.models import Vendor

JSON_FIELDS = ("servers", "tools", "skills", "drift")
COLUMNS = ("id", "name", "kind", "source", "ref", "subdir", "plugin_dir", "servers", "categories", "auth", "status",
           "tools", "skills", "drift", "error", "checked_at", "subtype")


class VendorStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.database_url, row_factory=dict_row)

    @staticmethod
    def _values(vendor: Vendor) -> list[Any]:
        data = vendor.model_dump(mode="json")
        return [Jsonb(data[c]) if c in JSON_FIELDS else data[c] for c in COLUMNS]

    def add(self, vendor: Vendor) -> Vendor:
        placeholders = ", ".join(["%s"] * len(COLUMNS))
        try:
            with self._connect() as conn:
                conn.execute(f"INSERT INTO vendors ({', '.join(COLUMNS)}) VALUES ({placeholders})", self._values(vendor))
        except psycopg.errors.UniqueViolation:
            raise VendorExists(vendor.id) from None
        return vendor

    def save(self, vendor: Vendor) -> Vendor:
        assignments = ", ".join(f"{c} = %s" for c in COLUMNS[1:])
        with self._connect() as conn:
            done = conn.execute(f"UPDATE vendors SET {assignments}, updated_at = now() WHERE id = %s",
                                [*self._values(vendor)[1:], vendor.id])
            if done.rowcount == 0:
                raise VendorNotFound(vendor.id)
        return vendor

    def get(self, vendor_id: str) -> Vendor:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM vendors WHERE id = %s", (vendor_id,)).fetchone()
        if row is None:
            raise VendorNotFound(vendor_id)
        return Vendor(**row)

    def list(self) -> list[Vendor]:
        with self._connect() as conn:
            return [Vendor(**r) for r in conn.execute("SELECT * FROM vendors ORDER BY name, id").fetchall()]

    def delete(self, vendor_id: str) -> None:
        with self._connect() as conn:
            if conn.execute("DELETE FROM vendors WHERE id = %s", (vendor_id,)).rowcount == 0:
                raise VendorNotFound(vendor_id)
