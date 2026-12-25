"""Serves the tool catalog over MCP (streamable HTTP) at /mcp.

Every request must carry `Authorization: Bearer <run token>`. The token names the RunContext of one agent run,
which decides the tools the run sees and where its proposals and questions go. The harness gets the token in
the run's MCP config (`constellation_mcp_config`) and never shows it to the model.

The server is stateless: each request stands alone, so a restart of Constellation never strands a run's
MCP session.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from mcp import types
from mcp.server.lowlevel import Server
from pydantic_core import to_jsonable_python
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from starlette.responses import JSONResponse
from starlette.routing import Route

from constellation.redaction import scrub_obj

from constellation.tools.catalog import ToolCall, ToolFailure, tools_for
from constellation.tools.run_tokens import RunContext, RunTokens

SERVER_NAME = "constellation"
MCP_PATH = "/mcp"
RUN_CONTEXT_KEY = "constellation_run_context"


@dataclass
class ToolServices:
    """What the tools work with. `start_scan(path, name) -> job id` is set by the app when scanning is on."""

    graph: Any
    questions: Any
    proposals: Any
    start_scan: Callable[[str, str | None], str] | None = None
    vendors: Any = None  # VendorStore, for the connection tools
    loops: Any = None  # LoopStore, for the loop tools


def constellation_mcp_config(base_url: str, token: str) -> dict[str, Any]:
    """The MCP server entry a harness run needs to reach these tools."""
    return {"type": "http", "url": base_url.rstrip("/") + MCP_PATH, "headers": {"Authorization": f"Bearer {token}"}}


@contextlib.contextmanager
def run_access(tokens: RunTokens, base_url: str, context: RunContext) -> Iterator[dict[str, Any]]:
    """A token for one run, as the MCP server entry the harness needs; the token is revoked when the run ends."""
    token = tokens.issue(context)
    try:
        yield constellation_mcp_config(base_url, token)
    finally:
        tokens.revoke(token)


def _run_context(ctx: Any) -> RunContext:
    request = getattr(ctx, "request", None)
    context = request.scope.get(RUN_CONTEXT_KEY) if request is not None else None
    if context is None:  # the HTTP wrapper below always sets it; this is only reachable by a wiring mistake
        raise ToolFailure("no run context")
    return context


def build_server(services: ToolServices) -> Server:
    async def list_tools(ctx: Any, _params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[
            types.Tool(name=t.name, description=t.description, input_schema=t.input_schema,
                       annotations=types.ToolAnnotations(read_only_hint=t.read_only,
                                                         destructive_hint=False))
            for t in tools_for(_run_context(ctx))])

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        context = _run_context(ctx)
        tool = next((t for t in tools_for(context) if t.name == params.name), None)
        if tool is None:
            return _error(f"tool {params.name!r} is not available in this run")
        try:
            # Handlers use blocking database calls; keep them off the event loop.
            result = await asyncio.to_thread(tool.handler, ToolCall(services, context, dict(params.arguments or {})))
        except ToolFailure as exc:
            return _error(str(exc))
        except KeyError as exc:
            return _error(f"missing argument {exc}")
        except Exception as exc:  # a tool bug goes back to the model as an error, not a crashed run
            return _error(f"{type(exc).__name__}: {exc}")
        text = json.dumps(scrub_obj(to_jsonable_python(result, fallback=str)), default=str)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)])

    return Server(SERVER_NAME, on_list_tools=list_tools, on_call_tool=call_tool)


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], is_error=True)


class _RequireRunToken:
    """ASGI wrapper: 401 unless the bearer token names a live run; otherwise passes the RunContext along."""

    def __init__(self, inner: Any, tokens: RunTokens) -> None:
        self.inner, self.tokens = inner, tokens

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = auth.partition(" ")
        context = self.tokens.resolve(token.strip()) if scheme.lower() == "bearer" else None
        if context is None:
            await JSONResponse({"error": "a valid run token is required"}, status_code=401,
                               headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        scope[RUN_CONTEXT_KEY] = context
        await self.inner(scope, receive, send)


def mount_tools(app: FastAPI, services: ToolServices, tokens: RunTokens) -> None:
    """Add POST/GET/DELETE /mcp to `app` and run the MCP session manager inside the app's lifespan."""
    manager = StreamableHTTPSessionManager(app=build_server(services), stateless=True, json_response=True)
    endpoint = _RequireRunToken(StreamableHTTPASGIApp(manager), tokens)
    app.router.routes.append(Route(MCP_PATH, endpoint=endpoint, methods=["GET", "POST", "DELETE"]))
    app.state.run_tokens = tokens
    app.state.tool_services = services

    outer = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a: Any):
        a.state.loop = asyncio.get_running_loop()  # synchronous callbacks (start_scan) schedule work on it
        async with manager.run():
            async with outer(a) as state:
                yield state

    app.router.lifespan_context = lifespan
