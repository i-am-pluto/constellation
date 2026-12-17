#!/usr/bin/env bash
# Run every test suite against ONE test Postgres (constellation-testdb, port 55442).
# Suites drop and recreate the public schema, so run them sequentially (this script does).
# Usage: dev/run-tests.sh [pytest args]   (default: -q -rs)
set -euo pipefail
cd "$(dirname "$0")/.."

PORT=${TEST_DB_PORT:-55442}
DB=${TEST_DB_NAME:-constellation_test}
URL="postgresql://postgres:constellation_test@127.0.0.1:${PORT}/${DB}"

if ! pg_isready -q -h 127.0.0.1 -p "$PORT" 2>/dev/null && ! (echo > /dev/tcp/127.0.0.1/"$PORT") 2>/dev/null; then
  docker start constellation-testdb >/dev/null 2>&1 || docker run -d --name constellation-testdb \
    -e POSTGRES_PASSWORD=constellation_test -e POSTGRES_DB=constellation_test \
    -p 127.0.0.1:55442:5432 postgres:16 >/dev/null
  for _ in $(seq 1 30); do (echo > /dev/tcp/127.0.0.1/"$PORT") 2>/dev/null && break; sleep 1; done
  sleep 2
fi

export GRAPH_TEST_DATABASE_URL="$URL" QUESTIONS_TEST_DATABASE_URL="$URL" AGENTS_TEST_DATABASE_URL="$URL" \
       T36_TEST_DATABASE_URL="$URL" BOARD_TEST_DATABASE_URL="$URL" ONBOARDING_TEST_DATABASE_URL="$URL" \
       TRANSCRIPTS_TEST_DATABASE_URL="$URL" SESSIONS_API_TEST_DATABASE_URL="$URL" E2E_TEST_DATABASE_URL="$URL"

# some UI tests build the app without their own DB and need DATABASE_URL set (test_t113_fixes d71)
export DATABASE_URL="$URL"

if [ "$#" -eq 0 ]; then set -- -q -rs; fi
exec python -m pytest "$@"
