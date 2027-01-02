package cli_test

import (
	"fmt"
	"os"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
)

func TestGraphIndexWithARepoNotOnThisMachine(t *testing.T) {
	s := graphOf(t, "repos:\n  orders: { path: ../orders }\n  payments: { path: ../payments }\n  web-checkout: { path: ../web-checkout }\n",
		map[string]string{"orders": "repo: orders\n", "payments": "repo: payments\n", "web-checkout": "repo: web-checkout\n"})
	s.writeMode("bin/cbm", fakeGraph, 0o755)
	s.env = []string{"CSTL_CBM_BIN=" + s.abs("bin/cbm")}
	s.write("orders/app.py", "\n\ncall\n")
	s.mkdir("web-checkout")
	index := func(missing string) {
		t.Helper()
		got := s.run("graph", "index")
		if got.code != 1 {
			t.Errorf("exit = %d, want 1: %+v", got.code, got)
		}
		assertContains(t, got.stdout, `"failed":[{"repo":"`+missing+`"`, `"links":1`)
	}
	edgeIs := func(stale bool) {
		t.Helper()
		if e := edge(t, decode[model.GraphView](s, "graph", "show"), "orders", "web-checkout"); e.Stale != stale {
			t.Errorf("edge = %+v, want stale %v", e, stale)
		}
	}
	// The link between the repos that are here is saved.
	index("payments")
	edgeIs(false)

	s.mkdir("payments")
	if err := os.Remove(s.abs("web-checkout")); err != nil {
		t.Fatal(err)
	}
	index("web-checkout")
	edgeIs(true)
	view := decode[model.GraphView](s, "graph", "show")
	if view.Coverage == nil || !slices.Equal(view.Coverage.StaleRepos, []string{"web-checkout"}) {
		t.Errorf("coverage = %+v", view.Coverage)
	}
}

func TestMermaidEscapesHostileNamesInHubs(t *testing.T) {
	links := "links:\n"
	for i := range 8 {
		links += fmt.Sprintf("  - { to: \"t%d\\\"]) --> evil\\nclick n0\" }\n", i)
	}
	s := graphOf(t, "repos: {}\n", map[string]string{"a": links})
	out := s.ok("graph", "show", "--format", "mermaid")
	for line := range strings.Lines(out) {
		if line = strings.TrimSuffix(line, "\n"); !statement.MatchString(line) {
			t.Errorf("not a statement: %q", line)
		}
	}
	assertContains(t, out, `h0(["8 apps: t0#34;]) --#62; evil click n0, `, "n0 --> h0")
}

// Schema 2 wrote role lists with no `expected`, and evidence with a `hash`.
func TestSchema2ContextStillLoads(t *testing.T) {
	s := graphOf(t, "roles: [logs, database]\n", map[string]string{
		"orders": "owners: [x]\nfacts:\n  - { fact: f, evidence: [{ repo: r, path: app.py, line: 1, hash: abc123 }] }\n",
	})
	assertContains(t, s.ok("app", "orders"), `"found":true`, `"fact":"f"`, "gaps are not computed")
	got := s.run("check")
	assertContains(t, got.stdout, `"code":"unknown_key"`, "facts[0].evidence[0].hash")
}
