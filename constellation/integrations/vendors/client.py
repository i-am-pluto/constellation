"""Using a vendor's MCP servers with its stored login: build run configs, call tools, refresh tokens.

Nothing here starts an interactive login. A missing or dead login marks the vendor `needs_login` and the
caller gets a short error; a person reconnects the vendor from the vendors page.
"""

from __future__ import annotations

import copy
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx2
from mcp.shared.auth import OAuthToken

from constellation.shared.redaction import scrub
from constellation.integrations.vendors import tokens
from constellation.integrations.vendors.exceptions import LoginExpired, NeedsLogin
from constellation.integrations.vendors.inspect import open_session
from constellation.integrations.vendors.models import StoredLogin, ToolOutcome
from constellation.integrations.vendors.store import VendorStore

log = logging.getLogger(__name__)
REFRESH_MARGIN = timedelta(minutes=15)  # the CLI cannot refresh a token mid-run: leave room for a long run
LOGIN_EXPIRED = "login expired: reconnect the vendor"
MAX_TOOL_OUTPUT_CHARS = 20_000


def _database_url(database_url: str | None) -> str:
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    return url


async def _refresh(vendor_id: str, server: str, login: StoredLogin, database_url: str) -> StoredLogin:
    token, client = login.secret.get("token") or {}, login.secret.get("client") or {}
    if not (token.get("refresh_token") and login.token_endpoint and client.get("client_id")):
        raise LoginExpired(vendor_id)
    form = {"grant_type": "refresh_token", "refresh_token": token["refresh_token"], "client_id": client["client_id"]}
    if login.resource:
        form["resource"] = login.resource
    if client.get("client_secret"):
        form["client_secret"] = client["client_secret"]
    async with httpx2.AsyncClient(timeout=30) as http:
        response = await http.post(login.token_endpoint, data=form)
    if response.status_code != 200:
        log.info("token refresh for vendor %s/%s failed with HTTP %s", vendor_id, server, response.status_code)
        raise LoginExpired(vendor_id)
    fresh = OAuthToken.model_validate_json(response.content)
    if not fresh.refresh_token:  # servers may keep the old refresh token valid without resending it
        fresh.refresh_token = token["refresh_token"]
    login.secret["token"] = fresh.model_dump(mode="json", exclude_none=True)
    login.expires_at = tokens.expiry(fresh)
    tokens.save(vendor_id, server, login, database_url)
    return login


async def auth_headers(vendor_id: str, server: str, database_url: str | None = None) -> dict[str, str]:
    """HTTP headers that authenticate to this vendor server; refreshes an OAuth token close to expiry."""
    url = _database_url(database_url)
    login = tokens.load(vendor_id, server, url)
    if login is None or login.env_var:
        return {}
    if login.kind == "static":
        value = login.secret["token"]
        return {login.header: value} if login.header else {"Authorization": f"Bearer {value}"}
    if login.expires_at is not None and login.expires_at - datetime.now(timezone.utc) < REFRESH_MARGIN:
        login = await _refresh(vendor_id, server, login, url)
    access = (login.secret.get("token") or {}).get("access_token")
    if not access:
        raise LoginExpired(vendor_id)
    return {"Authorization": f"Bearer {access}"}


async def server_config(vendor_id: str, server: str, config: dict[str, Any],
                        database_url: str | None = None) -> dict[str, Any]:
    """The server config with the login applied: headers for http servers, an env variable for stdio ones."""
    config = copy.deepcopy(config)
    url = _database_url(database_url)
    if config.get("type") == "stdio":
        login = tokens.load(vendor_id, server, url)
        if login is not None and login.env_var:
            config["env"] = {**(config.get("env") or {}), login.env_var: login.secret["token"]}
        return config
    headers = await auth_headers(vendor_id, server, url)
    if headers:
        config["headers"] = {**(config.get("headers") or {}), **headers}
    return config


def mark_needs_login(vendor_id: str, database_url: str | None = None, error: str = LOGIN_EXPIRED) -> None:
    store = VendorStore(_database_url(database_url))
    vendor = store.get(vendor_id)
    store.save(vendor.model_copy(update={"status": "needs_login", "error": error}))


async def call_tool(vendor_id: str, server: str, tool: str, args: dict[str, Any],
                    database_url: str | None = None) -> ToolOutcome:
    url = _database_url(database_url)
    vendor = VendorStore(url).get(vendor_id)
    if vendor.status == "disabled":
        return ToolOutcome(ok=False, error="this vendor is disabled")
    if server not in vendor.servers:
        return ToolOutcome(ok=False, error=f"vendor {vendor_id} has no server {server!r}")
    try:
        config = await server_config(vendor_id, server, vendor.servers[server], url)
        async with open_session(config, {}) as session:
            result = await session.call_tool(tool, args)
    except (LoginExpired, NeedsLogin):
        mark_needs_login(vendor_id, url)
        return ToolOutcome(ok=False, error=LOGIN_EXPIRED)
    except BaseExceptionGroup as group:
        if any(isinstance(e, NeedsLogin) for e in group.exceptions):
            mark_needs_login(vendor_id, url)
            return ToolOutcome(ok=False, error=LOGIN_EXPIRED)
        return ToolOutcome(ok=False, error=scrub(f"{type(group.exceptions[0]).__name__}: {group.exceptions[0]}"))
    except Exception as exc:
        return ToolOutcome(ok=False, error=scrub(f"{type(exc).__name__}: {exc}")[:500])
    text = "\n".join(getattr(c, "text", "") or "" for c in result.content)
    text = scrub(text)[:MAX_TOOL_OUTPUT_CHARS]
    return ToolOutcome(ok=not result.is_error, content=text, error=text if result.is_error else None)
