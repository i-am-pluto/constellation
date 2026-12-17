"""Logging a person in to a vendor with OAuth, using the MCP SDK's OAuthClientProvider.

The provider does the protocol: protected resource metadata (RFC 9728), authorization server metadata,
client registration, PKCE, the resource parameter (RFC 8707) and token exchange. Constellation supplies the
two places a browser is involved: `start` returns the authorize URL for the person to open, and the
/oauth/callback route hands the code back to the waiting flow.

How the client identifies itself, in order: a client id the person configured for the vendor, then a
client ID metadata document (CIMD) when Constellation is reachable from the internet over https and
CONSTELLATION_OAUTH_CIMD=1, then dynamic registration.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata

from constellation.vendors import client as vendor_client
from constellation.vendors import service
from constellation.vendors.models import Vendor
from constellation.vendors.store import VendorStore
from constellation.vendors.tokens import PostgresTokenStorage

DEFAULT_PUBLIC_URL = "http://127.0.0.1:7811"
LOGIN_WAIT_S = 600  # how long a started login waits for the person to finish in the browser
START_WAIT_S = 30


def public_url() -> str:
    return (os.environ.get("CONSTELLATION_PUBLIC_URL") or DEFAULT_PUBLIC_URL).rstrip("/")


def redirect_uri() -> str:
    return f"{public_url()}/oauth/callback"


def client_metadata_url() -> str | None:
    """The CIMD client id, or None to fall back to dynamic registration.

    CIMD needs an https URL the vendor's authorization server can fetch from the internet. A tailnet or
    loopback address is not one, so it is opt-in with CONSTELLATION_OAUTH_CIMD=1.
    """
    if os.environ.get("CONSTELLATION_OAUTH_CIMD") != "1" or not public_url().startswith("https://"):
        return None
    return f"{public_url()}/oauth/client-metadata.json"


def client_metadata() -> OAuthClientMetadata:
    return OAuthClientMetadata(client_name="Constellation", redirect_uris=[redirect_uri()],
                               grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                               token_endpoint_auth_method="none")


def client_metadata_document() -> dict[str, Any]:
    return {"client_id": client_metadata_url() or f"{public_url()}/oauth/client-metadata.json",
            **client_metadata().model_dump(mode="json", exclude_none=True)}


class LoginStateUnknown(LookupError):
    pass


@dataclass
class PendingLogin:
    vendor_id: str
    server: str
    code: asyncio.Future
    finished: asyncio.Future
    task: asyncio.Task | None = None
    started: float = field(default_factory=time.monotonic)


PENDING: dict[str, PendingLogin] = {}  # by OAuth state


def _drop_stale() -> None:
    now = time.monotonic()
    for state in [s for s, p in PENDING.items() if now - p.started > LOGIN_WAIT_S]:
        PENDING.pop(state).code.cancel()


async def start(vendor: Vendor, server: str, store: VendorStore, *, client_id: str | None = None,
                client_secret: str | None = None) -> str | None:
    """Begin a login. Returns the URL to open, or None if the stored login already works (vendor re-inspected)."""
    _drop_stale()
    config = vendor.servers.get(server)
    if config is None or config.get("type") != "http":
        raise ValueError(f"{server!r} is not an http server of this vendor")
    storage = PostgresTokenStorage(vendor.id, server, store.database_url)
    if client_id:
        await storage.set_client_info(OAuthClientInformationFull(
            client_id=client_id, client_secret=client_secret or None, redirect_uris=[redirect_uri()],
            grant_types=["authorization_code", "refresh_token"], response_types=["code"],
            token_endpoint_auth_method="client_secret_post" if client_secret else "none"))
    loop = asyncio.get_running_loop()
    authorize_url: asyncio.Future = loop.create_future()
    code: asyncio.Future = loop.create_future()
    finished: asyncio.Future = loop.create_future()

    async def on_redirect(url: str) -> None:
        state = parse_qs(urlparse(url).query).get("state", [""])[0]
        PENDING[state] = PendingLogin(vendor.id, server, code, finished, task)
        if not authorize_url.done():
            authorize_url.set_result(url)

    async def on_callback() -> AuthorizationCodeResult:
        return await asyncio.wait_for(code, LOGIN_WAIT_S)

    provider = OAuthClientProvider(config["url"], client_metadata(), storage, redirect_handler=on_redirect,
                                   callback_handler=on_callback, client_metadata_url=client_metadata_url())
    # Recorded with the tokens, so runs can refresh them later without discovery.
    storage.refresh_details = lambda: {
        "token_endpoint": str(provider.context.oauth_metadata.token_endpoint) if provider.context.oauth_metadata
        else None, "resource": provider.context.get_resource_url()}

    async def prepare(name: str, cfg: dict[str, Any]) -> dict[str, Any]:
        # The server being logged in uses the interactive provider; the vendor's other servers their stored login.
        return cfg if name == server else await vendor_client.server_config(vendor.id, name, cfg, store.database_url)

    async def login_and_inspect() -> Vendor:
        inspected = await service.inspect(vendor.model_copy(update={"auth": "oauth"}), prepare=prepare,
                                          auth_for=lambda name: provider if name == server else None)
        saved = store.save(inspected)
        if not finished.done():
            finished.set_result(saved)
        return saved

    task = asyncio.create_task(login_and_inspect())
    done, _ = await asyncio.wait({task, authorize_url}, timeout=START_WAIT_S, return_when=asyncio.FIRST_COMPLETED)
    if authorize_url in done:
        return authorize_url.result()
    if task in done:
        return None  # no login needed: the stored token worked
    task.cancel()
    raise TimeoutError("the vendor's authorization server did not answer in time")


async def finish(code: str, state: str, iss: str | None = None) -> Vendor:
    """Hand the code from the browser redirect to the waiting flow and wait for the vendor to be inspected."""
    pending = PENDING.pop(state, None)
    if pending is None or pending.code.done():
        raise LoginStateUnknown(state)
    pending.code.set_result(AuthorizationCodeResult(code=code, state=state, iss=iss))
    return await asyncio.wait_for(asyncio.shield(pending.finished), START_WAIT_S * 2)
