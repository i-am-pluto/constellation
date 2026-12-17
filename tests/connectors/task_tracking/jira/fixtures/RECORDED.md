# Recorded fixtures (Jira via remote Atlassian MCP)

Recorded 2026-12-17 with the session's Atlassian MCP tools (same server and tool names as `McpRemote`),
plus one `McpRemote` call to `getAccessibleAtlassianResources` to confirm the wire framing
(`content[0]` is `{"type": "text", "text": "<json>"}` and the JSON is `{"data": ...}`).

Queries: `getAccessibleAtlassianResources`; `searchJiraIssuesUsingJql` (one project, 2 most recent, fields
summary/status/priority/updated/labels/assignee/issuetype); `getJiraIssue` (one old issue, default view).

Only the STRUCTURE was kept. Every summary, description, name, key, id, cloudId, URL and page token was replaced
by an obviously fake value. Writes (create/edit/comment) were never called live; their parameter names come from the
tool schemas, and their reply shapes are not recorded (the plugin passes the reply through).
Not recorded: pagination page 2 (search_page2.json is derived from the recorded envelope), comments reads.
