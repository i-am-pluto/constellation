#!/bin/sh
# Installs cstl, sets up its context repo and adds the cstl skill to the coding agents you choose.
# Safe to run again: that is how you update.
set -eu

repo_url=${CSTL_REPO_URL:-https://github.com/i-am-pluto/constellation.git}
bin_dir=${CSTL_BIN_DIR:-$HOME/.local/bin}
harnesses=
context=
force=

usage() {
	cat <<'EOF'
usage: install.sh [--for claude,codex,omp,pi|all] [--context <dir|git-url>] [--force]
  --for      coding agents to set up (asked when not given)
  --context  context repo: a directory, or a git URL to clone (default: the current one, else ~/cstl-context)
  --force    switch to --context when another one is already recorded
CSTL_BIN_DIR sets where cstl goes (default ~/.local/bin).
EOF
}

die() { echo "install: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
	case $1 in
	--for) [ $# -gt 1 ] || die "--for needs a value"; harnesses=$2; shift 2 ;;
	--context) [ $# -gt 1 ] || die "--context needs a value"; context=$2; shift 2 ;;
	--force) force=--force; shift ;;
	-h | --help) usage; exit 0 ;;
	*) die "unknown argument: $1 (see --help)" ;;
	esac
done

if [ -z "$harnesses" ]; then
	found=
	for h in claude codex omp pi; do
		! command -v "$h" >/dev/null 2>&1 || found="$found${found:+,}$h"
	done
	# Piped into sh, stdin is the script, so the answer comes from the terminal.
	(: </dev/tty) 2>/dev/null || die "no terminal to ask on; pass --for claude,codex,omp,pi"
	printf 'Set up which coding agents? claude,codex,omp,pi or all [%s]: ' "$found" >/dev/tty
	read -r harnesses </dev/tty
	[ -n "$harnesses" ] || harnesses=$found
fi
[ "$harnesses" != all ] || harnesses=claude,codex,omp,pi
harnesses=$(echo "$harnesses" | tr ',' ' ')
[ -n "$(echo $harnesses)" ] || die "no coding agent chosen"
for h in $harnesses; do
	case $h in
	claude | codex | omp | pi) ;;
	*) die "unknown coding agent: $h (claude, codex, omp, pi)" ;;
	esac
done

command -v go >/dev/null 2>&1 || die "Go is needed to build cstl: https://go.dev/dl"
command -v git >/dev/null 2>&1 || die "git is needed"

work=
trap '[ -z "$work" ] || rm -rf "$work"' EXIT
src=$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)
if ! grep -qx 'module constellation' "$src/go.mod" 2>/dev/null; then
	work=$(mktemp -d)
	git clone --quiet --depth 1 "$repo_url" "$work/src"
	src=$work/src
fi

echo "install: building cstl"
mkdir -p "$bin_dir"
bin_dir=$(cd "$bin_dir" && pwd)
(cd "$src" && CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o "$bin_dir/cstl" ./cmd/cstl)
cstl=$bin_dir/cstl

case $context in
*://* | *@*:*)
	url=$context
	context=$HOME/cstl-context
	if [ -d "$context/.git" ]; then
		[ "$(git -C "$context" remote get-url origin 2>/dev/null)" = "$url" ] ||
			die "$context is another repo; clone $url yourself and pass its directory to --context"
	else
		git clone --quiet "$url" "$context"
	fi
	;;
'')
	# Asked from /, so only a recorded or CSTL_CONTEXT one answers.
	context=$(cd / && "$cstl" here 2>/dev/null | sed -n 's/^{"context":"\([^"]*\)".*/\1/p')
	[ -n "$context" ] || context=$HOME/cstl-context
	;;
esac
"$cstl" init "$context" $force >/dev/null
[ -e "$context/.git" ] || git -C "$context" init --quiet
echo "install: context repo $context"
# Without an author the agent cannot commit what it records.
git -C "$context" config user.email >/dev/null ||
	echo "install: set git user.name and user.email, or your agent cannot commit to the context repo"

for h in $harnesses; do
	case $h in
	claude) skills=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills ;;
	codex) skills=${CODEX_HOME:-$HOME/.codex}/skills ;;
	omp) skills=$HOME/.omp/agent/skills ;;
	pi) skills=${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/skills ;;
	esac
	mkdir -p "$skills/cstl"
	cp "$src/plugin/cstl/SKILL.md" "$src/plugin/cstl/instructions.md" "$src/plugin/cstl/init.sh" "$skills/cstl/"
	sh "$skills/cstl/init.sh" "$h"
done

case :$PATH: in
*":$bin_dir:"*) ;;
*) echo "install: add $bin_dir to PATH, or your agent will not find cstl" ;;
esac
command -v codebase-memory-mcp >/dev/null 2>&1 || [ -n "${CSTL_CBM_BIN:-}" ] ||
	echo "install: optional: codebase-memory-mcp 0.13.0 lets 'cstl graph index' find links in code"
echo "install: done. Restart your coding agent, open a repo and ask it to onboard it into cstl."
echo "install: to build the context from your past work, ask it for 'cstl learn'."
