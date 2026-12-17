#!/usr/bin/env bash
# Helper the agent may run: list indices matching a pattern through the plugin (remote MCP login).
# Usage: list_indices.sh [pattern]. Needs the Claude Code credential file (CONSTELLATION_MCP_CREDENTIALS).
set -euo pipefail
exec python -c 'import sys,json
from constellation.connectors.plugins.logs_search.opensearch.plugin import OpenSearchLogs
print(json.dumps(OpenSearchLogs("OPENSEARCH_MCP_URL").list_indices(sys.argv[1] if len(sys.argv) > 1 else None), indent=2))' "$@"
