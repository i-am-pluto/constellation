package cli_test

import (
	"flag"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

var update = flag.Bool("update", false, "rewrite the golden answers")

// Stands in for codebase-memory-mcp: orders calls payments at one place.
const fakeGraph = `#!/bin/sh
[ "$1" != --version ] || { echo "codebase-memory-mcp 0.13.0"; exit; }
case "$*" in
*cross-repo-intelligence*) echo '{"status":"success"}' ;;
*index_repository*) echo '{"status":"indexed"}' ;;
*query_graph*)
	while [ "$1" != --project ]; do shift; done
	case "$2" in
	*-orders) printf '{"rows":[["CROSS_HTTP_CALLS","%s","app.py",3,"%s","api.py","POST","/v1/refunds",""]]}\n' "$2" "${2%orders}web-checkout" ;;
	*) echo '{"rows":[]}' ;;
	esac ;;
esac
`

type golden struct {
	name string
	code int
	args []string
	// before changes the sandbox for this step and the ones after it.
	before func(*sandbox)
}

var clock = regexp.MustCompile(`\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z`)

// Every command and every error code, in one story: each step sees what the ones before it did.
func TestGoldenOutputs(t *testing.T) {
	s := newSandbox(t)
	s.writeMode("bin/cbm", fakeGraph, 0o755)
	s.write("ctx/workspace.yml", "repos:\n  orders: { path: ../orders }\n  payments: { path: ../payments }\n  web-checkout: { path: ../web-checkout }\n"+
		"connectors:\n  opensearch: { url: \"http://opensearch:9200\" }\n")
	for _, repo := range []string{"orders", "payments", "web-checkout"} {
		s.write(repo+"/README.md", repo)
	}
	// The fixtures cite line 11.
	s.write("orders/app.py", strings.Repeat("\n", 10)+"requests.post(PAYMENTS + \"/v1/charges\")\n")
	s.write("ctx/agents/triager.md", triagerAgent)
	s.write("ctx/plugins/public/plugin.yml", "source: superpowers@official\n")
	s.env = []string{"CSTL_CBM_BIN=" + s.abs("bin/cbm")}
	steps := []golden{
		{name: "version", args: []string{"version"}},
		{name: "learn-scan", args: []string{"learn", "scan", "--from", "shell"}, before: func(s *sandbox) {
			s.write(".bash_history", "ssh edge \"kubectl get pods | grep api\"\nmysql -uroot -pZq9 -h db\n")
		}},
		{name: "init", args: []string{"init", s.abs("new")}},
		{name: "check", args: []string{"check"}},
		{name: "reindex", args: []string{"reindex"}},
		{name: "graph-status-never", args: []string{"graph", "status"}},
		{name: "graph-index", args: []string{"graph", "index"}},
		{name: "graph-status", args: []string{"graph", "status"}},
		{name: "graph-show", args: []string{"graph", "show"}},
		{name: "graph-show.mmd", args: []string{"graph", "show", "--format", "mermaid"}},
		{name: "here", args: []string{"here"}},
		{name: "apps", args: []string{"apps"}},
		{name: "app", args: []string{"app", "orders"}},
		{name: "app-unknown", args: []string{"app", "order"}},
		{name: "links", args: []string{"links", "orders"}},
		{name: "how-role", args: []string{"how", "orders", "logs"}},
		{name: "how-app", args: []string{"how", "orders", "payments"}},
		{name: "how-role-not-recorded", args: []string{"how", "orders", "database"}},
		{name: "how-app-not-linked", args: []string{"how", "payments", "orders"}},
		{name: "search", args: []string{"search", "charge"}},
		{name: "search-nothing", args: []string{"search", "nosuchword"}},
		{name: "skills", args: []string{"skills"}},
		{name: "agents", args: []string{"agents"}},
		{name: "plugins", args: []string{"plugins"}},
		{name: "install-dry-run", args: []string{"install", "skill", "charges-client", "--dry-run"}},
		{name: "install", args: []string{"install", "agent", "triager"}},
		{name: "tasks-empty", args: []string{"tasks"}},
		{name: "task-add", args: []string{"task", "add", "Add idempotency keys", "--app", "orders"}},
		{name: "task-claim", args: []string{"task", "claim", "T-1", "--as", "agent-1"}},
		{name: "error-conflict", code: 4, args: []string{"task", "claim", "T-1", "--as", "agent-2"}},
		{name: "task-move", args: []string{"task", "move", "T-1", "review", "--note", "done"}},
		{name: "task", args: []string{"task", "T-1"}},
		{name: "task-unknown", args: []string{"task", "T-9"}},
		{name: "tasks", args: []string{"tasks", "--app", "orders"}},
		{name: "tasks-unknown-app", args: []string{"tasks", "--app", "order"}},
		{name: "statuses", args: []string{"statuses"}},
		{name: "status-add", args: []string{"status", "add", "qa", "--before", "done"}},
		{name: "status-edit", args: []string{"status", "edit", "qa", "--closed"}},
		{name: "status-rename", args: []string{"status", "rename", "review", "code_review"}},
		{name: "status-remove", args: []string{"status", "remove", "code_review", "--to", "qa"}},
		{name: "roles", args: []string{"roles"}},
		{name: "role-add", args: []string{"role", "add", "flags", "--description", "feature flags"}},
		{name: "role-edit", args: []string{"role", "edit", "flags", "--description", "flags"}},
		{name: "role-attach", args: []string{"role", "attach", "flags", "charges-client", "--do", "call", "--when", "flipping"}},
		{name: "role-detach", args: []string{"role", "detach", "flags", "charges-client"}},
		{name: "role-rename", args: []string{"role", "rename", "logs", "logging"}},
		{name: "role-remove", args: []string{"role", "remove", "flags"}},
		{name: "error-usage", code: 2, args: []string{"app"}},
		{name: "error-not-found", code: 3, args: []string{"task", "move", "T-9", "done"}},
		{name: "error-not-found-suggestions", code: 3, args: []string{"task", "add", "x", "--app", "order"}},
		{name: "check-problems", code: 1, args: []string{"check"}, before: func(s *sandbox) {
			s.write("ctx/apps/bad.md", "---\nname: bad\nlinks: [{ to: ghost }]\n---\n")
		}},
		{name: "error-invalid-file", code: 1, args: []string{"task", "move", "T-1", "done"}, before: func(s *sandbox) {
			s.write("ctx/tasks/T-1.md", "---\nstatus: [\n---\n")
		}},
		{name: "error-unavailable", code: 5, args: []string{"graph", "index"}, before: func(s *sandbox) {
			s.env = []string{"CSTL_CBM_BIN=" + s.abs("bin/none")}
		}},
		{name: "error-busy", code: 5, args: []string{"apps"}, before: func(s *sandbox) {
			holdWriteLock(s.t, s.db)
			s.write("ctx/apps/late.md", "---\nname: late\n---\n")
		}},
		{name: "error-internal", code: 1, args: []string{"apps"}, before: func(s *sandbox) {
			s.db = s.abs("corrupt.db")
			s.write("corrupt.db", strings.Repeat("not a database", 100))
		}},
	}
	for _, step := range steps {
		if step.before != nil {
			step.before(s)
		}
		dir := s.root
		if step.name == "here" {
			dir = s.abs("orders")
		}
		out := s.runIn(dir, step.args...)
		// An answer, or an error: never both.
		got, other := out.stdout, out.stderr
		if strings.HasPrefix(step.name, "error-") {
			got, other = other, got
		}
		if out.code != step.code || other != "" {
			t.Errorf("%s: exit %d, want %d: %s%s", step.name, out.code, step.code, out.stdout, out.stderr)
		}
		got = clock.ReplaceAllString(strings.ReplaceAll(got, s.root, "$ROOT"), "$$TIME")
		file := filepath.Join("golden", step.name)
		if filepath.Ext(file) == "" {
			file += ".json"
		}
		if *update {
			if err := os.WriteFile(file, []byte(got), 0o644); err != nil {
				t.Fatal(err)
			}
			continue
		}
		want, err := os.ReadFile(file)
		if err != nil || got != string(want) {
			t.Errorf("%s: %v\n got %s\nwant %s", step.name, err, got, want)
		}
	}
}

func TestExitCodes(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "x")
	s.task("claim", "T-1", "--as", "a")
	for _, c := range []struct {
		code int
		args []string
	}{
		{2, []string{"nonsense"}},
		{2, []string{"tasks", "--status", "nope"}},
		{2, []string{"apps", "-v"}},
		{2, []string{"learn", "scan", "--from", "claude,nope"}},
		{2, []string{"learn", "repos", "--since", "last week"}},
		{3, []string{"task", "move", "T-9", "review"}},
		{3, []string{"install", "skill", "nope"}},
		{4, []string{"task", "claim", "T-1", "--as", "b"}},
		{4, []string{"task", "move", "T-1", "done", "--from", "todo"}},
		{0, []string{"task", "T-9"}},
		{0, []string{"tasks", "--app", "nope"}},
		{0, []string{"app", "nope"}},
	} {
		if out := s.run(c.args...); out.code != c.code {
			t.Errorf("%v: exit %d, want %d: %s%s", c.args, out.code, c.code, out.stdout, out.stderr)
		}
	}
}
