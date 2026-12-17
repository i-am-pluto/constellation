#!/usr/bin/env bash
# Usage: failed_pipelines.sh <group/repo> [ref]   (needs glab + GITLAB_TOKEN in env)
set -euo pipefail
proj="${1:?project path required}"
enc="${proj//\//%2F}"
q="status=failed&per_page=20"
[ -n "${2:-}" ] && q="$q&ref=$2"
glab api "projects/$enc/pipelines?$q"
