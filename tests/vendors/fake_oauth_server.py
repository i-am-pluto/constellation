"""A protected MCP server with its own OAuth authorization server, for login tests.

Routes: /mcp (the echo MCP server, bearer token required), /.well-known/oauth-protected-resource[/mcp],
/.well-known/oauth-authorization-server, /register, /token. The test plays the browser: it reads the authorize
URL Constellation produces and calls Constellation's callback itself, so /authorize is never fetched.
"""

from __future__ import annotations

import base64
import hashlib
import socket
import threading
import time
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route


class FakeOAuthServer:
    def __init__(self) -> None:
        self.valid_tokens: set[str] = {"static-xyz"}
        self.challenge: str | None = None  # the PKCE challenge from the authorize URL, set by the test
        self.issued = 0
        self.registered: list[dict[str, Any]] = []
        self.token_requests: list[dict[str, str]] = []
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def _mcp_app(self):
        echo = MCPServer("echo")

        @echo.tool(annotations=ToolAnnotations(readOnlyHint=True))
        def lookup(text: str = "hi") -> str:
            """Echo text back."""
            return f"looked up {text}"

        @echo.tool(annotations=ToolAnnotations(readOnlyHint=False))
        def post(text: str) -> str:
            """Pretend to post."""
            return "posted"

        return echo.streamable_http_app(streamable_http_path="/", stateless_http=True, json_response=True,
                                        host="0.0.0.0")

    def app(self) -> Starlette:
        mcp_app = self._mcp_app()
        fake = self

        class RequireToken:
            def __init__(self, inner):
                self.inner = inner

            async def __call__(self, scope, receive, send):
                auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode()
                if scope["type"] == "http" and auth.removeprefix("Bearer ") not in fake.valid_tokens:
                    meta = f'{fake.base}/.well-known/oauth-protected-resource/mcp'
                    await JSONResponse({"error": "invalid_token"}, 401, headers={
                        "WWW-Authenticate": f'Bearer resource_metadata="{meta}"'})(scope, receive, send)
                    return
                await self.inner(scope, receive, send)

        async def resource_metadata(_r: Request):
            return JSONResponse({"resource": f"{fake.base}/mcp", "authorization_servers": [fake.base]})

        async def as_metadata(_r: Request):
            return JSONResponse({
                "issuer": fake.base, "authorization_endpoint": f"{fake.base}/authorize",
                "token_endpoint": f"{fake.base}/token", "registration_endpoint": f"{fake.base}/register",
                "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"]})

        async def register(r: Request):
            body = await r.json()
            fake.registered.append(body)
            return JSONResponse({**body, "client_id": "client-1", "client_id_issued_at": int(time.time())}, 201)

        async def token(r: Request):
            form = dict(await r.form())
            fake.token_requests.append(form)
            if form.get("grant_type") == "authorization_code":
                verifier = form.get("code_verifier", "")
                digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
                if form.get("code") != "good-code" or digest != fake.challenge:
                    return JSONResponse({"error": "invalid_grant"}, 400)
            elif form.get("grant_type") == "refresh_token":
                if not form.get("refresh_token", "").startswith("refresh-"):
                    return JSONResponse({"error": "invalid_grant"}, 400)
            else:
                return JSONResponse({"error": "unsupported_grant_type"}, 400)
            fake.issued += 1
            access = f"access-token-{fake.issued}"
            fake.valid_tokens.add(access)
            return JSONResponse({"access_token": access, "token_type": "Bearer", "expires_in": 3600,
                                 "refresh_token": f"refresh-{fake.issued}"})

        return Starlette(routes=[
            Route("/.well-known/oauth-protected-resource/mcp", resource_metadata),
            Route("/.well-known/oauth-protected-resource", resource_metadata),
            Route("/.well-known/oauth-authorization-server", as_metadata),
            Route("/register", register, methods=["POST"]),
            Route("/token", token, methods=["POST"]),
            Mount("/mcp", app=RequireToken(mcp_app)),
        ], lifespan=mcp_app.router.lifespan_context)

    def start(self) -> "FakeOAuthServer":
        self.server = uvicorn.Server(uvicorn.Config(self.app(), host="127.0.0.1", port=self.port, log_level="warning"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
