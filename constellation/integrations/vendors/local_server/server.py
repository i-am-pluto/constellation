"""Builds the local MCP server with the tool families asked for on the command line."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from constellation.shared.redaction import scrub_obj
from constellation.integrations.vendors.local_server import context_repo, docker_logs, gitlab, kubectl, markdown, opensearch, webhook

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)

# family -> [(tool name, function, annotations)]; the function's docstring and signature describe the tool.
FAMILIES: dict[str, list[tuple[str, Callable[..., Any], ToolAnnotations]]] = {
    "kubectl": [("kubectl_check", kubectl.check, READ), ("kubectl_get", kubectl.get, READ),
                ("kubectl_describe", kubectl.describe, READ), ("kubectl_logs", kubectl.logs, READ),
                ("kubectl_events", kubectl.events, READ), ("kubectl_run", kubectl.run, READ)],
    "context": [("context_check", context_repo.check, READ), ("context_guide", context_repo.guide, READ),
                ("context_list", context_repo.list_files, READ), ("context_read", context_repo.read, READ),
                ("context_search", context_repo.search, READ)],
    "docker-logs": [("docker_check", docker_logs.check, READ),
                    ("list_containers", docker_logs.list_containers, READ),
                    ("container_logs", docker_logs.container_logs, READ)],
    "gitlab": [("gitlab_check", gitlab.check, READ), ("gitlab_repo", gitlab.repo, READ),
               ("gitlab_changes", gitlab.changes, READ), ("gitlab_read_file", gitlab.read_file, READ),
               ("gitlab_search", gitlab.search, READ), ("gitlab_merge_requests", gitlab.merge_requests, READ),
               ("gitlab_pipelines", gitlab.pipelines, READ), ("gitlab_deployments", gitlab.deployments, READ),
               ("gitlab_api", gitlab.api, READ)],
    "opensearch": [("opensearch_search", opensearch.search, READ), ("opensearch_query", opensearch.query, READ),
                   ("opensearch_indices", opensearch.indices, READ), ("opensearch_mapping", opensearch.mapping, READ),
                   ("opensearch_count", opensearch.count, READ)],
    "webhook": [("webhook_check", webhook.check, READ), ("webhook_send", webhook.send, WRITE),
                ("webhook_post", webhook.post, WRITE)],
    "markdown": [("markdown_check", markdown.check, READ), ("markdown_list", markdown.list_docs, READ),
                 ("markdown_read", markdown.read, READ), ("markdown_search", markdown.search, READ),
                 ("markdown_grep", markdown.grep, READ), ("markdown_last_updated", markdown.last_updated, READ),
                 ("markdown_draft_update", markdown.draft_update, READ), ("markdown_history", markdown.history, READ),
                 ("markdown_write", markdown.write, WRITE)],
}


def _scrubbed(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Same signature for the schema; output redacted before it reaches the model."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return scrub_obj(fn(*args, **kwargs))

    return wrapper


def build_server(families: list[str]) -> MCPServer:
    unknown = set(families) - set(FAMILIES)
    if unknown or not families:
        raise SystemExit(f"choose tool families from {sorted(FAMILIES)}; got {families}")
    server = MCPServer("local")
    for family in families:
        for name, fn, annotations in FAMILIES[family]:
            server.tool(name=name, annotations=annotations)(_scrubbed(fn))
    return server
