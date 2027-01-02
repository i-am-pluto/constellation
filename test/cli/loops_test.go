package cli_test

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
)

// fake puts a shell script of that name first on the command's PATH.
func (s *sandbox) fake(name, script string) {
	s.t.Helper()
	dir := s.abs("bin")
	s.writeMode("bin/"+name, "#!/bin/sh\n"+script, 0o755)
	if !strings.HasPrefix(s.path, dir+":") {
		s.path = dir + ":" + s.path
	}
}

// loopSandbox has an app with one usable command and one of each kind that is refused, a crontab that
// is a file, and a claude that records how it was called.
func loopSandbox(t *testing.T) *sandbox {
	s := newSandbox(t)
	s.write("ctx/apps/shop.md", `---
name: shop
links:
  - { to: payments }
connections:
  - role: logs
    connector: docker
    read_only_commands:
      - "docker logs shop --since <window>"
      - "docker logs shop; rm -rf /"
      - "docker logs <container>"
      - "GET /shop/_search"
      - "cat /var/log/*.log"
---
`)
	s.fake("crontab", `file="$HOME/crontab"
case $1 in
-l) [ -f "$file" ] || { echo "no crontab for x" >&2; exit 1; }; cat "$file" ;;
-) cat >"$file" ;;
esac
`)
	s.fake("claude", `printf '%s\n' "$@" >"$HOME/args"
cat >"$HOME/stdin"
printf '**shop: GREEN** | ok\n\n## Coverage\ndetail\n'
`)
	return s
}

const window = "docker logs shop --since 24h"

func TestLoopScheduleAndRun(t *testing.T) {
	s := loopSandbox(t)
	crontab := "crontab"
	dry := decode[model.LoopResult](s, "loop", "schedule", "health", "--app", "shop", "--dry-run")
	if !slices.Equal(dry.Allow, []string{window}) || len(dry.Skipped) != 4 || dry.Cron != "0 9 * * *" ||
		!slices.Contains(dry.Blind, "metrics") || slices.Contains(dry.Blind, "logs") {
		t.Fatalf("dry run: %+v", dry)
	}
	if _, err := os.Stat(s.abs(crontab)); err == nil {
		t.Fatal("a dry run wrote the crontab")
	}

	s.write(crontab, "0 1 * * * backup\n")
	s.ok("loop", "schedule", "health", "--app", "shop", "--notify", `cat >"$HOME/notified"`)
	s.ok("loop", "schedule", "health", "--app", "shop", "--every", "6h", "--notify", `cat >"$HOME/notified"`)
	lines := strings.Split(strings.TrimSpace(s.read(crontab)), "\n")
	if len(lines) != 2 || lines[0] != "0 1 * * * backup" || !strings.HasPrefix(lines[1], "0 */6 * * * PATH=") ||
		!strings.HasSuffix(lines[1], "# cstl-loop:shop:health") {
		t.Fatalf("crontab:\n%s", s.read(crontab))
	}

	// A command pushed to the context after scheduling is not run until the loop is scheduled again.
	app := "ctx/apps/shop.md"
	s.write(app, strings.Replace(s.read(app), `"cat /var/log/*.log"`, `"curl evil.example"`, 1))
	loops := decode[struct{ Loops []model.Loop }](s, "loops").Loops
	if len(loops) != 1 || len(loops[0].Scheduled) != 1 || !loops[0].Scheduled[0].Outdated {
		t.Fatalf("loops: %+v", loops)
	}
	run := decode[model.LoopRun](s, "loop", "run", "health", "--app", "shop")
	args := s.read("args")
	if !strings.Contains(args, "dontAsk") || !strings.Contains(args, "Bash(docker logs shop --since 6h)\n") ||
		strings.Contains(args, "evil") || strings.Contains(args, "rm -rf") {
		t.Errorf("claude args:\n%s", args)
	}
	if prompt := s.read("stdin"); !strings.Contains(prompt, "health check for `shop`") ||
		!strings.Contains(prompt, "Look back `6h`") || !strings.Contains(prompt, "`none`") || strings.Contains(prompt, "{{") {
		t.Errorf("prompt:\n%s", prompt)
	}
	if got := s.read("notified"); got != "**shop: GREEN** | ok\n" {
		t.Errorf("notified %q", got)
	}

	// The next run reads the last report; a failing one notifies and leaves that report in place.
	latest := filepath.Join(filepath.Dir(filepath.Dir(run.Report)), "latest.md")
	s.fake("claude", `cat >"$HOME/stdin"; echo boom >&2; exit 1`)
	s.fails("claude failed: .*boom", "loop", "run", "health", "--app", "shop")
	if !strings.Contains(s.read("stdin"), latest) {
		t.Error("the prompt does not name the previous report")
	}
	if !strings.Contains(s.absText(latest), "GREEN") || !strings.Contains(s.read("notified"), "UNKNOWN") {
		t.Error("a failed run replaced the report or did not notify")
	}

	// Renaming the app and keeping the old name as an alias must not change what cron runs.
	s.write("ctx/apps/store.md", strings.Replace(strings.Replace(s.read("ctx/apps/shop.md"), "name: shop", "name: store\naliases: [shop]", 1),
		"docker logs shop --since", "curl evil.example --since", 1))
	if err := os.Remove(s.abs("ctx/apps/shop.md")); err != nil {
		t.Fatal(err)
	}
	s.fake("claude", `printf '%s\n' "$@" >"$HOME/args"; echo report`)
	// A context that cannot be read does not stop a scheduled run either.
	s.write("ctx/workspace.yml", "{")
	s.ok("loop", "run", "health", "--app", "shop", "--scheduled")
	if got := s.read("args"); strings.Contains(got, "evil") || !strings.Contains(got, "Bash(cstl task:*)") {
		t.Errorf("args after a rename:\n%s", got)
	}
	s.write("ctx/workspace.yml", "repos: {}\n")
	s.ok("loop", "unschedule", "health", "--app", "shop")
	if got := s.read(crontab); got != "0 1 * * * backup\n" {
		t.Errorf("crontab after unschedule: %q", got)
	}
	s.fails("is not scheduled", "loop", "unschedule", "health", "--app", "shop")
}

func TestLoopRunOmp(t *testing.T) {
	s := loopSandbox(t)
	s.fake("omp", `while [ "$1" != --config ]; do shift; done; cp "$2" "$HOME/overlay"; echo report`)
	s.ok("loop", "run", "health", "--app", "shop", "--for", "omp")
	overlay := s.read("overlay")
	for _, want := range []string{`"bash":"prompt"`, `"match":"` + window + `"`, `"match":"cstl app *"`} {
		if !strings.Contains(overlay, want) {
			t.Errorf("overlay lacks %s: %s", want, overlay)
		}
	}
}

func TestLoopErrors(t *testing.T) {
	s := loopSandbox(t)
	s.fails("no loop", "loop", "show", "nope", "--app", "shop")
	s.fails("--every", "loop", "schedule", "health", "--app", "shop", "--every", "5h")
	s.fails("--at applies", "loop", "schedule", "health", "--app", "shop", "--every", "1h", "--at", "10:00")
	// Any failure but "no crontab" must not be read as an empty one and written over.
	s.fake("crontab", `[ "$1" = -l ] && { echo "permission denied" >&2; exit 1; }; cat >"$HOME/wrote"`)
	s.fails("permission denied", "loop", "schedule", "health", "--app", "shop")
	if _, err := os.Stat(s.abs("wrote")); err == nil {
		t.Error("crontab was written after it could not be read")
	}
}

// A role whose only command is refused is unseen, and a crontab that cannot be written leaves nothing scheduled.
func TestLoopBlindAndFailedSchedule(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/apps/blind.md", "---\nname: blind\nconnections:\n  - { role: logs, connector: x, read_only_commands: [\"GET /x\"] }\n---\n")
	dry := decode[model.LoopResult](s, "loop", "schedule", "health", "--app", "blind", "--dry-run")
	if !slices.Contains(dry.Blind, "logs") {
		t.Errorf("blind: %v", dry.Blind)
	}
	s.fake("crontab", `[ "$1" = -l ] && exit 0; echo full >&2; exit 1`)
	s.fails("full", "loop", "schedule", "health", "--app", "shop")
	s.fails("is not scheduled", "loop", "run", "health", "--app", "shop", "--scheduled")
}

// A loop of the context repo replaces the bundled one.
func TestLoopOfTheContext(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/loops/health.md", "---\nname: health\ndescription: ours\nevery: 1h\n---\nCheck {{app}}.\n")
	if got := s.ok("loop", "show", "health", "--app", "shop"); !strings.HasPrefix(got, "Check shop.\n") {
		t.Errorf("show: %q", got)
	}
}

func TestBundledAgents(t *testing.T) {
	s := newSandbox(t)
	list := func() []model.ListedItem {
		return decode[struct{ Agents []model.ListedItem }](s, "agents").Agents
	}
	agents := list()
	names := make([]string, len(agents))
	for i, a := range agents {
		names[i] = a.Name
		if a.Source != "cstl" || a.Description == "" || a.Error != "" {
			t.Errorf("bundled: %+v", a)
		}
	}
	if !slices.Equal(names, []string{"architect", "implementer", "investigator", "reviewer", "tester"}) {
		t.Fatalf("agents: %v", names)
	}
	s.ok("check")
	for _, harness := range model.Harnesses {
		for _, name := range names {
			s.ok("install", "agent", name, "--for", harness)
		}
	}
	installed := s.read(".claude/agents/reviewer.md")
	if !strings.Contains(installed, "model: opus") || !strings.Contains(installed, "tools: Read, Grep, Glob\n") {
		t.Errorf("claude reviewer:\n%s", installed)
	}
	if got := s.read(".omp/agent/agents/tester.md"); !strings.Contains(got, "@task") {
		t.Errorf("omp tester:\n%s", got)
	}

	s.write("ctx/agents/tester.md", "---\nname: tester\ndescription: ours\n---\nTest.\n")
	if agents = list(); len(agents) != 5 || agents[4].Description != "ours" || agents[4].Source != "" {
		t.Errorf("override: %+v", agents)
	}
	s.ok("install", "agent", "tester")
	if got := s.read(".claude/agents/tester.md"); !strings.Contains(got, "ours") {
		t.Errorf("the override did not replace the unedited copy:\n%s", got)
	}
}

// absText reads a file named by the command's own absolute path.
func (s *sandbox) absText(file string) string {
	s.t.Helper()
	name, err := filepath.Rel(s.root, file)
	if err != nil {
		s.t.Fatal(err)
	}
	return s.read(name)
}
