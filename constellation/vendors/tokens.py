"""Vendor logins in Postgres (`vendor_tokens`), always encrypted. Also the mcp TokenStorage the OAuth flow uses."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import psycopg
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from psycopg.rows import dict_row

from constellation.vendors.secrets import decrypt, encrypt


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return url


@dataclass
class StoredLogin:
    kind: Literal["oauth", "static"]
    secret: dict[str, Any]  # decrypted {"token": ..., "client": ...}
    token_endpoint: str | None = None
    resource: str | None = None
    header: str | None = None
    env_var: str | None = None
    expires_at: datetime | None = None


def load(vendor_id: str, server: str, database_url: str | None = None) -> StoredLogin | None:
    with psycopg.connect(database_url or _database_url(), row_factory=dict_row) as conn:
        row = conn.execute("SELECT * FROM vendor_tokens WHERE vendor_id = %s AND server = %s",
                           (vendor_id, server)).fetchone()
    if row is None:
        return None
    return StoredLogin(kind=row["kind"], secret=json.loads(decrypt(row["ciphertext"])),
                       token_endpoint=row["token_endpoint"], resource=row["resource"], header=row["header"],
                       env_var=row["env_var"], expires_at=row["expires_at"])


def save(vendor_id: str, server: str, login: StoredLogin, database_url: str | None = None) -> None:
    sealed = encrypt(json.dumps(login.secret))  # raises SecretKeyMissing before anything is written
    with psycopg.connect(database_url or _database_url()) as conn:
        conn.execute(
            "INSERT INTO vendor_tokens (vendor_id, server, kind, ciphertext, token_endpoint, resource, header, env_var,"
            " expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (vendor_id, server) DO UPDATE SET"
            " kind = EXCLUDED.kind, ciphertext = EXCLUDED.ciphertext, token_endpoint = EXCLUDED.token_endpoint,"
            " resource = EXCLUDED.resource, header = EXCLUDED.header, env_var = EXCLUDED.env_var,"
            " expires_at = EXCLUDED.expires_at, updated_at = now()",
            (vendor_id, server, login.kind, sealed, login.token_endpoint, login.resource, login.header,
             login.env_var, login.expires_at))


def expiry(token: OAuthToken) -> datetime | None:
    return datetime.now(timezone.utc) + timedelta(seconds=token.expires_in) if token.expires_in else None


class PostgresTokenStorage:
    """mcp.client.auth.TokenStorage for one vendor server.

    `refresh_details() -> {"token_endpoint", "resource"}` is set by the login flow; it is saved with the tokens
    so that later refreshes need no discovery."""

    def __init__(self, vendor_id: str, server: str, database_url: str | None = None) -> None:
        self.vendor_id, self.server, self.database_url = vendor_id, server, database_url
        self.refresh_details: Callable[[], dict[str, str | None]] = dict

    def _current(self) -> StoredLogin:
        found = load(self.vendor_id, self.server, self.database_url)
        if found is None or found.kind != "oauth":
            return StoredLogin(kind="oauth", secret={})
        return found

    async def get_tokens(self) -> OAuthToken | None:
        login = self._current()
        token = login.secret.get("token")
        if not token:
            return None
        if login.expires_at is not None:  # report the time left, so the client knows when to refresh
            token = {**token, "expires_in": int((login.expires_at - datetime.now(timezone.utc)).total_seconds())}
        return OAuthToken(**token)

    async def set_tokens(self, tokens: OAuthToken) -> None:
        login = self._current()
        login.secret["token"] = tokens.model_dump(mode="json", exclude_none=True)
        login.expires_at = expiry(tokens)
        details = self.refresh_details()
        login.token_endpoint = details.get("token_endpoint") or login.token_endpoint
        login.resource = details.get("resource") or login.resource
        save(self.vendor_id, self.server, login, self.database_url)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        client = self._current().secret.get("client")
        return OAuthClientInformationFull(**client) if client else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        login = self._current()
        login.secret["client"] = client_info.model_dump(mode="json", exclude_none=True)
        save(self.vendor_id, self.server, login, self.database_url)
