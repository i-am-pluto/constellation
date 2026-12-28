"""The local MCP server: each tool family on demand, write tools marked as such."""

from __future__ import annotations

import asyncio
import sys

from constellation.integrations.vendors.inspect import list_tools
from constellation.integrations.vendors.local_server.server import FAMILIES, build_server


def test_families_and_access():
    tools = asyncio.run(list_tools("local", {"type": "stdio", "command": sys.executable,
                                             "args": ["-m", "constellation.integrations.vendors.local_server", "webhook",
                                                      "markdown"]}, {}))
    access = {t.name: t.access for t in tools}
    assert access["webhook_send"] == "write" and access["markdown_write"] == "write"
    assert access["markdown_read"] == "read" and not any(n.startswith("kubectl_") for n in access)


def test_every_family_builds():
    for family in FAMILIES:
        assert build_server([family]) is not None
