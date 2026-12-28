# Constellation

> **Status.** This app (Python, web UI, its own agent harness) is what runs today. It is being replaced by a
> plugin for omp and Claude Code: milestone 1 of 7 is built, in [`plugin/`](plugin/README.md). See [`docs/plugin/design.md`](docs/plugin/design.md)
> ([page](docs/plugin/design.html)) and [`docs/plugin/spike-results.md`](docs/plugin/spike-results.md).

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

On a machine with Claude Code logged in (`claude auth login`), the default claude-code mode:

```bash
dev/serve.sh --install        # .venv, an env file in ~/.config/constellation (0600, generated secret key),
                              # Postgres from compose on 127.0.0.1:55443, and a systemd user unit on 127.0.0.1:7811
tailscale serve --bg --https=8459 http://127.0.0.1:7811   # optional: reach it from your tailnet
```

Set `CONSTELLATION_PUBLIC_URL` (the https URL) and `CONSTELLATION_REPOS_ROOT` (the folder holding the
repositories to onboard) before `--install`, or edit the env file afterwards; `CONSTELLATION_ALLOWED_HOSTS` is
filled from the public URL. Then open the chat and say "scan /path/to/repo".

In a container (claude-sdk mode, API credentials): `docker compose --profile container up -d --build`; see
`docs/model-access.md`. `DESIGN.md` explains how it fits together.

## Test it

```bash
dev/run-tests.sh              # starts a throwaway Postgres on 127.0.0.1:55442 if none is running
```
