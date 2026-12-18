# ledger

Keeps a running ledger of household expenses. Owned by the platform team.

- Data: one database on the shared Postgres server; `DATABASE_URL` comes from `.env`.
- Runs as the `ledger` container on the `shared-net` network, port 7900 on loopback.
- Tests: `npm test`.
