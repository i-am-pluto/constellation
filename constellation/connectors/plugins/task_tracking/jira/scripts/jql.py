#!/usr/bin/env python3
"""Read-only JQL search through the plugin. Usage: scripts/jql.py 'project = PAY AND statusCategory != Done' [limit]
Uses the Claude Code login via McpRemote; prints key, status, summary per line. Needs no env vars."""
import sys

from constellation.connectors.plugins.task_tracking.jira.plugin import JiraPlugin

if len(sys.argv) < 2:
    sys.exit(__doc__)
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 25
for i in JiraPlugin("JIRA_MCP_URL").search({}, sys.argv[1], limit):
    print(i["key"], i["status"], i["summary"], sep="\t")
