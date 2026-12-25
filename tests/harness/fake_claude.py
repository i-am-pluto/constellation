#!/usr/bin/env python3
"""Stands in for the `claude` CLI in tests.

`claude auth status --json` answers from FAKE_CLAUDE_LOGGED_IN. Any other call records its argv, stdin and the
MCP config it was given (to FAKE_CLAUDE_RECORD), prints the stream in FAKE_CLAUDE_STREAM, writes
FAKE_CLAUDE_STDERR to stderr and exits with FAKE_CLAUDE_EXIT.
"""
import json
import os
import stat
import sys

args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    logged_in = os.environ.get("FAKE_CLAUDE_LOGGED_IN") == "1"
    print(json.dumps({"loggedIn": logged_in, "authMethod": "claude.ai" if logged_in else None}))
    sys.exit(0)

record = {"argv": args, "stdin": sys.stdin.read(), "cwd": os.getcwd(),
          "env_keys": sorted(k for k in os.environ if k.startswith("CONSTELLATION_") or k == "DATABASE_URL")}
if "--mcp-config" in args:
    path = args[args.index("--mcp-config") + 1]
    record["mcp_config"] = json.load(open(path))
    record["mcp_config_mode"] = oct(stat.S_IMODE(os.stat(path).st_mode))
with open(os.environ["FAKE_CLAUDE_RECORD"], "w") as f:
    json.dump(record, f)
if os.environ.get("FAKE_CLAUDE_STREAM"):
    sys.stdout.write(open(os.environ["FAKE_CLAUDE_STREAM"]).read())
sys.stderr.write(os.environ.get("FAKE_CLAUDE_STDERR", ""))
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
