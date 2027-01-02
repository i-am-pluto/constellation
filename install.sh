#!/bin/sh
# Installs cstl, sets up its context repo and adds the cstl skill to the coding agents you choose.
# Safe to run again: that is how you update.
set -eu

repo_url=${CSTL_REPO_URL:-https://github.com/i-am-pluto/constellation.git}
release_url=${CSTL_RELEASE_URL:-https://github.com/i-am-pluto/constellation/releases/download}
# The release workflow sets this in the install.sh it publishes, which then installs that release and no other.
pinned=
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
CSTL_VERSION picks a release, such as v2.1.0 (default: the one this script was published with, else the latest).
The script of a checkout builds that checkout instead.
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

command -v git >/dev/null 2>&1 || die "git is needed"

work=
trap '[ -z "$work" ] || rm -rf "$work"' EXIT
mkdir -p "$bin_dir"
bin_dir=$(cd "$bin_dir" && pwd)
cstl=$bin_dir/cstl
src=$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)
if [ -z "$pinned" ] && grep -qx 'module constellation' "$src/go.mod" 2>/dev/null; then
	command -v go >/dev/null 2>&1 || die "Go is needed to build from a checkout: https://go.dev/dl"
	echo "install: building cstl"
	(cd "$src" && CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o "$cstl" ./cmd/cstl)
else
	command -v curl >/dev/null 2>&1 || die "curl is needed"
	case $(uname -s) in
	Linux) os=linux ;;
	Darwin) os=darwin ;;
	*) die "no binary for $(uname -s); build from a checkout" ;;
	esac
	case $(uname -m) in
	x86_64 | amd64) arch=amd64 ;;
	aarch64 | arm64) arch=arm64 ;;
	*) die "no binary for $(uname -m); build from a checkout" ;;
	esac
	version=${CSTL_VERSION:-$pinned}
	[ -n "$version" ] || version=$(git ls-remote --tags --refs --sort=-v:refname "$repo_url" |
		sed -n 's|.*refs/tags/\(v[0-9][0-9.]*\)$|\1|p' | head -n 1)
	[ -n "$version" ] || die "no release found at $repo_url"

	echo "install: downloading cstl $version"
	work=$(mktemp -d)
	# The skill comes from the same tag as the binary.
	git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$version" "$repo_url" "$work/src"
	src=$work/src
	name=cstl-$os-$arch
	curl -fsSL -o "$work/$name" "$release_url/$version/$name" || die "cannot download $name of $version"
	curl -fsSL -o "$work/SHA256SUMS" "$release_url/$version/SHA256SUMS" || die "cannot download SHA256SUMS of $version"
	if command -v sha256sum >/dev/null 2>&1; then
		sum=$(sha256sum "$work/$name")
	else
		sum=$(shasum -a 256 "$work/$name")
	fi
	grep -qx "${sum%% *}  $name" "$work/SHA256SUMS" || die "checksum of $name does not match; nothing installed"
	# Moved into place, so a running cstl is not written over.
	cp "$work/$name" "$cstl.new"
	chmod 755 "$cstl.new"
	mv "$cstl.new" "$cstl"
fi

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
	# A glob, so that an older tag, which lacks some of these files, still installs.
	cp "$src"/plugin/cstl/*.md "$src/plugin/cstl/init.sh" "$skills/cstl/"
	# Slash commands: /cstl:<name> in Claude Code (a subdirectory) and omp (the file name).
	for command in "$src"/plugin/cstl/commands/*.md; do
		[ -f "$command" ] || continue
		case $h in
		claude) target=${skills%/skills}/commands/cstl/${command##*/} ;;
		omp) target=${skills%/skills}/commands/cstl:${command##*/} ;;
		*) continue ;;
		esac
		mkdir -p "${target%/*}"
		cp "$command" "$target"
	done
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
