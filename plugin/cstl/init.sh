#!/bin/sh
# Writes the cstl block into a harness's instruction file, or removes it.
# usage: init.sh [--remove] <claude|codex|omp|pi>...
set -eu

here=$(cd "$(dirname "$0")" && pwd)
begin='<!-- cstl:begin -->'
end='<!-- cstl:end -->'
remove=

die() { echo "cstl init: $*" >&2; exit 1; }

[ "${1:-}" != --remove ] || { remove=1; shift; }
[ $# -gt 0 ] || die "usage: init.sh [--remove] <claude|codex|omp|pi>..."

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

for harness in "$@"; do
	case $harness in
	claude) file=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md ;;
	codex) file=${CODEX_HOME:-$HOME/.codex}/AGENTS.md ;;
	omp) file=$HOME/.omp/agent/AGENTS.md ;;
	pi) file=${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/AGENTS.md ;;
	*) die "unknown harness: $harness (claude, codex, omp, pi)" ;;
	esac

	if [ -f "$file" ]; then
		# Drops the old block; an unpaired marker would take the user's text with it, so it stops instead.
		awk -v begin="$begin" -v end="$end" '
			$0 == begin { if (inside) exit 1; inside = 1; next }
			$0 == end { if (!inside) exit 1; inside = 0; next }
			!inside { if ($0 == "") { blank++; next } for (; blank > 0; blank--) print ""; print }
			END { if (inside) exit 1 }
		' "$file" >"$tmp" || die "$file has a broken cstl block; fix the markers, then run this again"
	else
		[ -z "$remove" ] || continue
		: >"$tmp"
	fi

	if [ -z "$remove" ]; then
		[ ! -s "$tmp" ] || echo >>"$tmp"
		{ echo "$begin"; cat "$here/instructions.md"; echo "$end"; } >>"$tmp"
	fi

	mkdir -p "$(dirname "$file")"
	# Written through, not moved over, so a symlinked file stays a symlink.
	cat "$tmp" >"$file"
	echo "cstl init: ${remove:+removed from }$file"
done
