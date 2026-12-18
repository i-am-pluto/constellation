"""Constellation's own MCP server for tools that run on this machine: kubectl, glab, OpenSearch, webhooks, docs.

Each family reads its account settings from environment variables, which the vendor's login and settings
supply (for example KUBE_CONTEXT or GITLAB_TOKEN). Everything that varies per application (namespace,
project, index) is a tool argument the agent takes from the edge's connection info.
"""
