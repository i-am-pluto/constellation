#!/bin/sh
# Installs cstl, sets up its context repo and adds the cstl skill to the coding agents you choose.
# Safe to run again: that is how you update.
set -eu

repo_url=${CSTL_REPO_URL:-https://github.com/i-am-pluto/constellation.git}
release_url=${CSTL_RELEASE_URL:-https://github.com/i-am-pluto/constellation/releases/download}
# The release workflow sets this in the install.sh it publishes, which then installs that release and no other.
pinned=
bin_dir=${CSTL_BIN_DIR:-$HOME/.local/bin}
# The code graph tool, pinned with the checksums of its release; internal/store/codegraph requires this version.
cbm_version=0.13.0
cbm_url=${CSTL_CBM_URL:-https://github.com/DeusData/codebase-memory-mcp/releases/download/v$cbm_version}
graph=${CSTL_NO_GRAPH:+no}
harnesses=
context=
force=

usage() {
	cat <<'EOF'
usage: install.sh [--for claude,codex,omp,pi|all] [--context <dir|git-url>] [--force] [--no-graph]
  --for      coding agents to set up (asked when not given)
  --context  context repo: a directory, or a git URL to clone (default: the current one, else ~/cstl-context)
  --force    switch to --context when another one is already recorded
  --no-graph do not download codebase-memory-mcp, which "cstl graph index" needs (also: CSTL_NO_GRAPH=1)
CSTL_BIN_DIR sets where cstl goes (default ~/.local/bin).
CSTL_VERSION picks a release, such as v2.1.0 (default: the one this script was published with, else the latest).
The script of a checkout builds that checkout instead.
EOF
}

die() { echo "install: $*" >&2; exit 1; }
step() { printf '\n%s\n' "$*"; }
say() { printf '  %s\n' "$*"; }
row() { printf '    %-13s %s\n' "$1" "$2"; }
# What the user still has to do; shown together at the end so that it is not lost in the middle.
todo=
later() { todo="$todo  - $*
"; }
# A path as the user would type it.
short() {
	case $1 in
	"$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
	*) printf '%s' "$1" ;;
	esac
}
sha256() {
	if command -v sha256sum >/dev/null 2>&1; then
		sum=$(sha256sum "$1")
	else
		sum=$(shasum -a 256 "$1")
	fi
	printf '%s' "${sum%% *}"
}
version_of() { "$1" version 2>/dev/null | sed -n 's/.*"version":"\([^"]*\)".*/\1/p'; }

while [ $# -gt 0 ]; do
	case $1 in
	--for) [ $# -gt 1 ] || die "--for needs a value"; harnesses=$2; shift 2 ;;
	--context) [ $# -gt 1 ] || die "--context needs a value"; context=$2; shift 2 ;;
	--force) force=--force; shift ;;
	--no-graph) graph=no; shift ;;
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
before=$([ ! -x "$cstl" ] || version_of "$cstl" || true)
step "[1/3] cstl, the command your coding agents run"
src=$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)
if [ -z "$pinned" ] && grep -qx 'module constellation' "$src/go.mod" 2>/dev/null; then
	command -v go >/dev/null 2>&1 || die "Go is needed to build from a checkout: https://go.dev/dl"
	say "building from the checkout at $(short "$src")"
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

	say "downloading cstl $version for $os/$arch from $release_url/$version"
	work=$(mktemp -d)
	# The skill comes from the same tag as the binary.
	git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$version" "$repo_url" "$work/src" 2>"$work/clone.log" ||
		die "cannot clone $version of $repo_url: $(cat "$work/clone.log")"
	src=$work/src
	name=cstl-$os-$arch
	curl -fsSL -o "$work/$name" "$release_url/$version/$name" || die "cannot download $name of $version"
	curl -fsSL -o "$work/SHA256SUMS" "$release_url/$version/SHA256SUMS" || die "cannot download SHA256SUMS of $version"
	grep -qx "$(sha256 "$work/$name")  $name" "$work/SHA256SUMS" || die "checksum of $name does not match; nothing installed"
	say "checksum matches SHA256SUMS"
	# Moved into place, so a running cstl is not written over.
	cp "$work/$name" "$cstl.new"
	chmod 755 "$cstl.new"
	mv "$cstl.new" "$cstl"
fi
now=$(version_of "$cstl")
case $before in
'') state=new ;;
"$now") state="reinstalled" ;;
*) state="updated from $before" ;;
esac
say "installed $(short "$cstl") ($now, $state)"

# The code graph tool goes beside cstl. One that is already there, of any version, is left as it is.
# Its own "install" is never run: it would change the coding agents' configuration.
fetch_graph() {
	case $(uname -s)-$(uname -m) in
	Linux-x86_64 | Linux-amd64) platform=linux-amd64 ;;
	Linux-aarch64 | Linux-arm64) platform=linux-arm64 ;;
	Darwin-x86_64) platform=darwin-amd64 ;;
	Darwin-arm64) platform=darwin-arm64 ;;
	*) return 1 ;;
	esac
	case $platform in
		linux-amd64) build=linux-amd64-portable want=1d5faa15a19db9237fc5ccba5820f9c8c097b9e5001e28e99df7af98614c7681 ;;
		linux-arm64) build=linux-arm64-portable want=499af48ba7988bb32c5a416bb7eadf1d199224fa9f0f05133d83bb6da300e558 ;;
		darwin-amd64) build=darwin-amd64 want=b09ecd25a5c48c2488372cb499ede085375eb3fd5832b6eb4560051234eab2ca ;;
		darwin-arm64) build=darwin-arm64 want=c4ec889c02b6d002173090ac12edd4e4070186b09375650bdf42336be63093ba ;;
	esac
	archive=codebase-memory-mcp-$build.tar.gz
	[ -n "$work" ] || work=$(mktemp -d)
	say "downloading codebase-memory-mcp $cbm_version for the code graph (about 50 MB)"
	curl -fsSL -o "$work/$archive" "$cbm_url/$archive" || return 1
	[ "$(sha256 "$work/$archive")" = "$want" ] || return 1
	# Unpacked where it goes: it is 350 MB, more than some /tmp holds.
	new=$bin_dir/codebase-memory-mcp.new
	tar -xzOf "$work/$archive" codebase-memory-mcp >"$new" && chmod 755 "$new" &&
		mv "$new" "$bin_dir/codebase-memory-mcp" || { rm -f "$new"; return 1; }
	say "installed $(short "$bin_dir/codebase-memory-mcp")"
}
if [ -z "${CSTL_CBM_BIN:-}" ] && ! command -v codebase-memory-mcp >/dev/null 2>&1 && [ ! -e "$bin_dir/codebase-memory-mcp" ]; then
	if [ "$graph" = no ] || ! fetch_graph; then
		[ "$graph" = no ] || say "could not install codebase-memory-mcp $cbm_version; cstl works without it"
		later "optional: install codebase-memory-mcp $cbm_version so 'cstl graph index' can find calls between apps in code"
	fi
fi

step "[2/3] context repo, what your agents know about your apps (markdown in git)"
case $context in
*://* | *@*:*)
	url=$context
	context=$HOME/cstl-context
	if [ -d "$context/.git" ]; then
		[ "$(git -C "$context" remote get-url origin 2>/dev/null)" = "$url" ] ||
			die "$context is another repo; clone $url yourself and pass its directory to --context"
	else
		say "cloning $url"
		git clone --quiet "$url" "$context"
	fi
	;;
'')
	# Asked from /, so only a recorded or CSTL_CONTEXT one answers.
	context=$(cd / && "$cstl" here 2>/dev/null | sed -n 's/^{"context":"\([^"]*\)".*/\1/p')
	[ -n "$context" ] || context=$HOME/cstl-context
	;;
esac
had=$([ ! -f "$context/workspace.yml" ] || echo 1)
"$cstl" init "$context" $force >/dev/null
[ -e "$context/.git" ] || git -C "$context" init --quiet
apps=0
for file in "$context"/apps/*.md; do
	[ ! -f "$file" ] || apps=$((apps + 1))
done
if [ -n "$had" ]; then
	say "using $(short "$context") ($apps apps recorded); your files are unchanged"
else
	say "created $(short "$context"), empty until you onboard a repo"
fi
remote=$(git -C "$context" remote get-url origin 2>/dev/null || true)
if [ -n "$remote" ]; then
	say "shared through $remote"
else
	say "local only; to share it with a team, push it to a git remote and they install with --context <url>"
fi
# Without an author the agent cannot commit what it records.
git -C "$context" config user.email >/dev/null ||
	later "set git user.name and user.email, or your agent cannot commit to the context repo"

step "[3/3] your coding agents"
start=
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
	say "$h"
	row skill "$(short "$skills/cstl")"
	# Slash commands: /cstl:<name> in Claude Code (a subdirectory) and omp (the file name).
	# The ones of an older release go first, so that a command renamed or removed does not stay.
	case $h in
	claude) rm -f "${skills%/skills}/commands/cstl"/*.md ;;
	omp) rm -f "${skills%/skills}/commands/cstl:"*.md ;;
	esac
	commands=
	for command in "$src"/plugin/cstl/commands/*.md; do
		[ -f "$command" ] || continue
		name=${command##*/}
		case $h in
		claude) target=${skills%/skills}/commands/cstl/${command##*/} ;;
		omp) target=${skills%/skills}/commands/cstl:${command##*/} ;;
		*) continue ;;
		esac
		mkdir -p "${target%/*}"
		cp "$command" "$target"
		commands="$commands /cstl:${name%.md}"
	done
	[ -z "$commands" ] || row commands "${commands# }"
	written=$(sh "$skills/cstl/init.sh" "$h")
	row instructions "$(short "${written#cstl init: }") (only the block between the cstl markers)"
	case $h in
	claude) invoke='/cstl' ;;
	codex) invoke='$cstl' ;;
	*) invoke='/skill:cstl' ;;
	esac
	start="$start$(printf '     %-7s %s onboard' "$h:" "$invoke")
"
	# Agents installed before are brought up to date; one the user edited is kept.
	case $h in
	claude) agents=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/agents ;;
	omp) agents=${PI_CODING_AGENT_DIR:-$HOME/.omp/agent}/agents ;;
	*) agents= ;;
	esac
	updated=
	for agent in "$src"/plugin/cstl/agents/*.md; do
		name=${agent##*/}
		[ -n "$agents" ] && [ -f "$agents/$name" ] && [ -f "$agent" ] || continue
		name=${name%.md}
		if out=$("$cstl" install agent "$name" --for "$h" --context "$context" 2>&1); then
			case $out in *'"status":"replaced"'*) updated="$updated $name" ;; esac
		else
			case $out in
			*"exists and differs"*) later "$h: kept your own $name agent; to take ours: cstl install agent $name --for $h --force" ;;
			*) later "$h: could not update the $name agent: $out" ;;
			esac
		fi
	done
	[ -z "$updated" ] || row "agents" "updated:$updated"
	command -v "$h" >/dev/null 2>&1 || later "$h is not on PATH here; install it, the files are ready for it"
done

case :$PATH: in
*":$bin_dir:"*) ;;
*) later "add cstl to PATH, or your agent will not find it: export PATH=\"$bin_dir:\$PATH\" (put it in your shell profile)" ;;
esac
# A scheduled loop keeps the prompt and commands it was scheduled with.
case $("$cstl" loops --context "$context" 2>/dev/null || true) in
*'"outdated":true'*) later "a scheduled loop is outdated: 'cstl loops' names it; see it with 'cstl loop schedule <loop> --app <app> --dry-run', then schedule it again" ;;
esac

[ -z "$todo" ] || {
	step "To fix"
	printf '%s' "$todo"
}
step "Next"
say "1. Restart your coding agent, so that it reads the new skill."
say "2. Open it in one of your repos and type:"
printf '%s' "$start"
say "   It reads the repo, shows what it would record and what it could not find, and asks before writing."
case " $harnesses " in
*" claude "* | *" omp "*)
	[ ! -d "$src/plugin/cstl/agents" ] ||
		say "   At the end, in claude and omp, it offers agents (architect, implementer, investigator, reviewer, tester) and a scheduled health report."
	;;
esac
say "3. Optional: ask for 'cstl learn' to fill the context from your past sessions and history. It asks first."
say "Upgrade later with: cstl upgrade (or /cstl:upgrade in claude and omp). Docs: https://github.com/i-am-pluto/constellation#readme"
