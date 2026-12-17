# Jira (task_tracking subtype)

Guidance, not a fence: use `raw` for any other allowlisted MCP tool.

## Auth and endpoint
Jira through the remote Atlassian MCP server, using the login Claude Code already holds (read at call time by
`McpRemote`; never copied or refreshed). `endpoint_ref` is the NAME of an env var holding the MCP URL; unset means
`https://mcp.atlassian.com/v2/mcp`. No token fields exist. If the login is missing or expired the plugin raises
`Unavailable` saying to re-authenticate in Claude Code. In a container the credentials file must be mounted read-only
and `CONSTELLATION_MCP_CREDENTIALS` must point at it.

## Scope (Application->Connector edge props)
`project` (key, e.g. `PAY`), optional `board`, `default_jql`, `cloud_id`. The cloudId is looked up once with
`getAccessibleAtlassianResources` and reused. `search` adds `project = <key>` when your JQL does not mention one.

## Recipes (JQL passed to `search`)
- Open work: `statusCategory != Done ORDER BY updated DESC`
- Mine: `assignee = currentUser() AND resolution = Unresolved`
- Recent bugs: `issuetype = Bug AND created >= -14d`
- Text: `text ~ "timeout" ORDER BY created DESC`
- By key: `key = PAY-123` (or use `get`)

## Tools
Read allowlist: `getAccessibleAtlassianResources`, `searchJiraIssuesUsingJql`, `getJiraIssue`, `listJiraIssueComments`.
Write allowlist (need `confirm=True`): `createJiraIssue`, `editJiraIssue`, `addOrEditJiraIssueComment`,
`transitionJiraIssue`. `create` takes `issue_type` (default Task) and other createJiraIssue params as kwargs (`labels`,
`priority`); `update` passes kwargs to `editJiraIssue` (`fields=[{"name": "Summary", "value": "x"}]`); descriptions and
comments are markdown.
`raw({"tool": "transitionJiraIssue", "args": {...}, "confirm": true})`; cloudId is filled in when omitted.

## Pitfalls
- Search is paged by `nextPageToken`; the plugin follows it until `limit` or `isLast`.
- Default view is compact; custom fields need `view: evidence` or explicit `customfield_*` ids (via `raw`).
- Issue text may contain personal data or client names; do not copy it into the graph.

## Script
`scripts/jql.py '<JQL>' [limit]` runs a read-only search through the plugin (run with the repo on PYTHONPATH).
