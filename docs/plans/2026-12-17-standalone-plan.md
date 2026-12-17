# Constellation standalone: final plan (2026-12-17)

## Vision

Constellation has two parts: a **harness** (an agent you chat with) and a **graph**
(applications, repositories, deployments, people, documents and connectors).

An application reaches an outside tool through an edge. Each edge stacks three layers of
guidance that the agent reads before it uses the tool:

1. **Category skill**, generic: how to work with any docs, comms, tracking or logs tool.
2. **Vendor skill**, from the vendor's own bundle: how Notion, Slack or Atlassian work.
3. **Connection card**, written on the edge: what this application uses there. For example
   `payments-api --documented_in--> Notion (Acme)` carries the workspace, the root page ids and
   search hints. `payments-api --notifies_via--> Slack (Acme)` carries the workspace, the
   channel, how to post and how to scan.

The worked example is Notion (docs) plus Slack (comms).

## Baseline (what the scan found)

- 504 tests pass. The 10 failures come from fixtures stripped from the share (radar,
  superset, code-review-graph) and from the missing `tasks/CONTRACTS.md`.
- Not standalone:
  - Jira, Slack and OpenSearch log in by reading Claude Code's `~/.claude/.credentials.json`.
  - The default model access is an internal gateway.
  - Radar needs Kerberos, and the image installs it.
  - Compose mounts `/home/dabasp`.
- The chat agent:
  - Each turn is a fresh `query()` with the last 30 events pasted in as JSON. There is no
    real session.
  - Replies are not streamed.
  - A proposal blocks the turn until someone clicks its card.
  - Every SKILL.md is pasted into the system prompt up front.
- The graph:
  - Node types are an enum plus a SQL CHECK. Edge types name vendor categories.
  - Search loads 5,000 nodes and filters them in Python.
  - The graph page and the chat's pane are two copies of the Cytoscape code. The fcose
    layout is never loaded.
  - Open bugs: D-25 (an app counts its children's questions), the 422 on a proposed node with
    no name, and facts that stay amber after you accept them.
- Connectors can only be listed. You cannot connect one, test it or attach it to an app.
  Onboard and Chat duplicate each other.
- Code readability:
  - 42 files point at task ids (`T40`, `T121`) whose task files are not shipped.
  - 27 tool handlers take an argument named `a`, and the schema helpers are named `_S`/`_O`.
  - Comments talk about contracts and waves instead of explaining the code.

## Plan

### 1. Make it standalone
- Start a separate git repo. Drop `.remember/` and the old screenshot runs.
- Remove the company-specific parts:
  - radar, superset and Kerberos
  - the internal gateway default
  - the `dabasp` paths
  - the tests that depend on the stripped fixtures
- Rewrite README, DESIGN, `.env.example` and compose for a fresh user.

### 2. Two harness modes
Both modes sit behind `HarnessRuntime`. `CONSTELLATION_HARNESS` chooses between them.

| | claude-code (default; all testing here) | claude-sdk |
|---|---|---|
| Runs | the `claude` CLI: `-p --output-format stream-json` | `claude-agent-sdk` |
| Model login | Claude Code's own login (`claude auth status`) | API key, any gateway, Bedrock or Vertex |
| Session per chat | `--session-id`, then `--resume` | `resume=` |
| Streaming | `--include-partial-messages` | `include_partial_messages` |
| Vendor plugins | `--plugin-dir` | `plugins=[{type: local}]` |
| Vendor MCP servers | generated `--mcp-config` | `mcp_servers` |
| Constellation tools | MCP over HTTP at `/mcp` | the same |

- The graph tools become one MCP server mounted at `/mcp`, built with the official `mcp`
  SDK. Each run gets a short-lived token tied to its chat.
- In claude-code mode each run is stateless (`--setting-sources project,local`).
  Claude Code's built-in tools are switched off. Only Constellation's tools and the
  vendors' read tools are allowed.

### 3. Vendors as first-class
- A **vendor** is either a Claude **MCP server** (a remote URL, or a local stdio command)
  or a Claude **plugin** (a directory or git URL with `.claude-plugin/plugin.json`,
  `skills/`, and optionally `.mcp.json`). Existing plugins, such as Atlassian's, are used
  unchanged.
- Onboarding a vendor: Add (URL, path or git) → Inspect → Connect → Test → Ready.
  - **Inspect** reads the manifest and skills, lists the tools, and sorts them into read and
    write. It uses the MCP tool annotations `readOnlyHint`/`destructiveHint` and lets a
    person override them.
  - **Connect** runs MCP OAuth (PKCE plus metadata discovery) or stores a static token.
    Tokens are encrypted in Postgres.
  - **Test** makes one read-only call.
- Maintaining a vendor:
  - Re-check health.
  - Detect tool drift: tools added, removed, or whose read/write label changed.
  - Update a plugin from its source.
  - Re-login when a token expires.
  - Disable or remove the vendor.
  - Each vendor shows its status and when it was last checked.
- A **connector** node is one account of a vendor (for example "Notion, Acme workspace").
  The app → connector edge carries the connection card: markdown with a small YAML header,
  editable in the UI.
- The native tools (kubectl, opensearch, webhook, markdown, gitlab) are rewrapped as one
  built-in plugin, served by a local stdio MCP server. Every tool then reaches the agent the
  same way.
- Example vendors shipped: `notion`, `slack`, `atlassian`, and `constellation-local`.
- Accepting a write card makes the server run that one MCP call itself, with the stored
  token. Constellation never reads Claude Code's own MCP logins.

### 4. Chat agent redesign
- A real session for each chat, with streamed replies over the existing SSE.
- Cards never block a turn:
  - A graph change or a vendor write becomes a card and the turn ends.
  - Accept applies it.
  - The agent sees the outcome on its next turn.
- Reads run freely. Writes always go through a card.
- Skills load when needed. The prompt lists only the skill names, and the stack for an edge
  (category → vendor → card) is loaded when that edge is used.
- The persona is generic: it speaks of "your graph and tools", not SDLC.
- Chat replaces Onboard. Graph, Board, Jobs and Vendors stay.

### 5. Graph
- Node and edge types become data in tables. Each edge type maps to a category, for example
  `documented_in ↔ docs` and `notifies_via ↔ comms`.
- A Postgres trigram index serves search. The neighbourhood API takes depth and type
  filters.
- One shared graph component replaces the two copies:
  - fcose vendored for real
  - click a node to show its neighbours
  - type filters and search
  - one legend
  - a card editor on edges
- Fix D-25, the nameless-node 422, and facts that stay amber after you accept them.

### 6. Readability refactor (throughout, not as a final pass)
- Clear names, for example `args` instead of `a` and `STRING_SCHEMA` instead of `_S`.
  Long functions get split where that makes them clearer.
- Remove every task-id reference.
- Docstrings and comments explain what the code does and why, for a reader who never saw the
  task files.
- Behaviour must not change except where the plan says so. Tests guard it.

### 7. Proof
- The existing suite stays green, and new tests cover every task.
- A Playwright journey runs in claude-code mode: chat → scan the sample app → add the Notion
  vendor → attach it with a card → ask "where are the docs for X" → screenshots reviewed.
- claude-sdk mode gets the same contract tests with a stubbed SDK. Its live smoke check runs
  only if an API key is provided; otherwise it is marked unverified.
- A live Notion or Slack login needs a human, so it is marked as such.

## Calls made (open to correction)
- No multi-user login this round. The app binds to localhost.
- Jira and Confluence are kept, inside the Atlassian vendor plugin.
- New dependencies: `mcp` and `cryptography`.
- The Questions page folds into Chat and Graph.
