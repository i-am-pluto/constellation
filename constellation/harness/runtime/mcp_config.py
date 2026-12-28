"""The MCP config file a harness run reads."""

from __future__ import annotations

from typing import Any


def write_mcp_config(directory: str, servers: dict[str, Any]) -> str:
    """Write the MCP servers (their auth headers included) to a new 0600 file in `directory`; return its path.
    A file keeps the headers off the CLI's argv, where any local user could read them."""
    import json
    import os
    path = os.path.join(directory, ".mcp-config.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"mcpServers": servers}, f)
    return path
