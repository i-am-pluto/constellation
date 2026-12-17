# Constellation

Constellation keeps a knowledge graph of your software estate (applications, repositories, deployments,
owners, documents, and the outside tools they use) and gives you an agent to talk to about it.

- **The graph** is built in three layers: deterministic scanners read your repositories, a model fills in what
  scanners cannot see, and you answer the questions that remain. Every fact records where it came from and how
  sure it is.
- **The agent** answers from the graph and from your tools. It never changes anything on its own: every change to
  the graph and every write to a tool is a proposal you accept or reject.
- **Vendors** are the outside tools: a Claude MCP server or a Claude plugin (Notion, Slack, Atlassian, ...).
  An application reaches a vendor through an edge in the graph that carries a short *connection info* note,
  for example which Notion pages hold the application's docs.

## Run it

```bash
cp .env.example .env          # set CONSTELLATION_REPOS and CONSTELLATION_SECRET_KEY
docker compose up -d db       # Postgres on 127.0.0.1:55443
dev/serve.sh                  # the app on http://127.0.0.1:7811, using your `claude` login
```

See `docs/model-access.md` for the two harness modes (claude-code and claude-sdk) and `DESIGN.md` for how
it fits together.

## Test it

```bash
dev/run-tests.sh              # starts a throwaway Postgres on 127.0.0.1:55442 if none is running
```
