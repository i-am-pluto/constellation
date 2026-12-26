"""The vendor library: what a person can onboard with one click.

Local bundles ship inside Constellation and run its own local MCP server. The catalog also lists the official
Claude plugins of common vendors, pinned to the commit the Claude plugin marketplace pins; they are fetched
from their git repositories when someone adds them, never at startup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

LIBRARY_DIR = Path(__file__).parent
CATEGORY_SKILLS_DIR = Path(__file__).resolve().parents[2] / "skills" / "categories"

LOCAL_BUNDLES: dict[str, Path] = {name: LIBRARY_DIR / name
                                  for name in ("kubernetes", "gitlab", "opensearch", "webhook", "markdown-docs",
                               "docker-logs", "context-repo")}

LOCAL_CATEGORIES = {"kubernetes": ["runtime"], "gitlab": ["source"], "opensearch": ["logs"], "webhook": ["comms"],
                    "markdown-docs": ["docs"],
                    "docker-logs": ["logs"], "context-repo": ["directory"]}

CATALOG: list[dict[str, Any]] = [
    *({"id": name, "name": name, "kind": "plugin", "source": str(path), "ref": None, "subdir": None,
       "categories": LOCAL_CATEGORIES[name], "notes": "Runs on this machine; set its settings after adding."}
      for name, path in LOCAL_BUNDLES.items()),
    {"id": "notion", "name": "Notion", "kind": "plugin", "categories": ["docs"],
     "source": "https://github.com/makenotion/claude-code-notion-plugin.git",
     "ref": "9847f2aa1a15f25df35ed1fb7b4557dbb60cd651", "subdir": None,
     "notes": "Official Notion plugin; OAuth login at mcp.notion.com."},
    {"id": "slack", "name": "Slack", "kind": "plugin", "categories": ["comms"],
     "source": "https://github.com/slackapi/slack-mcp-plugin.git",
     "ref": "6ea15dfc0ae807d72ee61e780ec99e1376d2b095", "subdir": None,
     "notes": "Official Slack plugin (mcp.slack.com). Slack has no dynamic client registration: log in with "
              "the client id of a Slack app whose redirect URL is this server's /oauth/callback."},
    {"id": "atlassian", "name": "Atlassian", "kind": "plugin", "categories": ["docs", "tracking"],
     "source": "https://github.com/atlassian/atlassian-mcp-server.git",
     "ref": "b74220d41142fae52b4f680c805b2ab81050991a", "subdir": None,
     "notes": "Official Atlassian plugin: Confluence and Jira (mcp.atlassian.com/v2)."},
    {"id": "sentry", "name": "Sentry", "kind": "plugin", "categories": ["alerts"],
     "source": "https://github.com/getsentry/plugin-claude.git",
     "ref": "73e53541d7af21672e27428c7067f4264b8a3d65", "subdir": None, "notes": "Official Sentry plugin."},
    {"id": "pagerduty", "name": "PagerDuty", "kind": "plugin", "categories": ["alerts"],
     "source": "https://github.com/PagerDuty/claude-code-plugins.git",
     "ref": "761cba75bd50fd561405c3b173ecf36084432089", "subdir": None, "notes": "Official PagerDuty plugins."},
    {"id": "datadog", "name": "Datadog", "kind": "plugin", "categories": ["logs", "alerts"],
     "source": "https://github.com/datadog-labs/claude-code-plugin.git",
     "ref": "a1603119c813f528b2d925a0ccadd73bf930550b", "subdir": None, "notes": "Datadog Labs plugin."},
]


def catalog_entry(catalog_id: str) -> dict[str, Any]:
    entry = next((e for e in CATALOG if e["id"] == catalog_id), None)
    if entry is None:
        raise KeyError(catalog_id)
    return entry


def category_skill(category: str) -> Path:
    """The generic skill of a category (docs, comms, ...): the first of the three layers on an edge."""
    return CATEGORY_SKILLS_DIR / category / "SKILL.md"
