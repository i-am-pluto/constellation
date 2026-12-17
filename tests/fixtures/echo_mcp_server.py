"""A tiny stdio MCP server for tests: one read-only tool (`echo`) and one write tool (`shout`)."""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("echo")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


@server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
def shout(text: str) -> str:
    """Return the text in capitals (stands in for a tool that changes something)."""
    return text.upper()


if __name__ == "__main__":
    server.run("stdio")
