package cli_test

import (
	"fmt"
	"os"
	"reflect"
	"regexp"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
)

// graphOf is a context with only these apps, each given as name and frontmatter.
func graphOf(t *testing.T, workspace string, apps map[string]string) *sandbox {
	t.Helper()
	s := newSandbox(t)
	s.write("ctx/workspace.yml", workspace)
	for _, name := range []string{"orders", "payments", "web-checkout"} {
		if _, given := apps[name]; !given {
			if err := os.Remove(s.abs("ctx/apps/" + name + ".md")); err != nil {
				t.Fatal(err)
			}
		}
	}
	for name, frontmatter := range apps {
		s.write("ctx/apps/"+name+".md", app(name, frontmatter))
	}
	return s
}

func edge(t *testing.T, view model.GraphView, from, to string) model.GraphEdge {
	t.Helper()
	for _, e := range view.Edges {
		if e.From == from && e.To == to {
			return e
		}
	}
	t.Fatalf("no edge %s -> %s in %+v", from, to, view.Edges)
	return model.GraphEdge{}
}

func node(t *testing.T, view model.GraphView, name string) model.GraphNode {
	t.Helper()
	for _, n := range view.Nodes {
		if n.Name == name {
			return n
		}
	}
	t.Fatalf("no node %s in %+v", name, view.Nodes)
	return model.GraphNode{}
}

func TestGraphShowMergesConnectorAndWrittenLinks(t *testing.T) {
	s := graphOf(t, "connectors:\n  pulse: { app: b }\n", map[string]string{
		"a": "links:\n  - { to: b, via: HTTP GET /report }\n  - { to: b, type: publishes }\nconnections:\n  - { role: metrics, connector: pulse }\n",
		"b": "",
	})
	view := decode[model.GraphView](s, "graph", "show")
	if len(view.Edges) != 1 {
		t.Fatalf("edges = %+v, want one", view.Edges)
	}
	e := edge(t, view, "a", "b")
	if !slices.Equal(e.Types, []string{"calls", "publishes"}) || !slices.Equal(e.FoundIn, []string{"context"}) ||
		!slices.Equal(e.Via, []string{"HTTP GET /report", "metrics connection"}) || e.Guessed || e.Stale {
		t.Errorf("edge = %+v", e)
	}
}

func TestGraphShowMarksGuessedAndStale(t *testing.T) {
	s := graphOf(t, "repos:\n  r: { path: ../r }\n", map[string]string{
		"a": "repo: r\nowners: [x]\nlinks:\n" +
			"  - { to: person }\n" +
			"  - { to: agent, by: agent }\n" +
			"  - { to: cited, by: agent, evidence: [{ repo: r, path: f, line: 1, text: call }] }\n" +
			"  - { to: doubtful, confidence: 0.79 }\n" +
			"  - { to: likely, confidence: 0.8 }\n" +
			"  - { to: old, status: stale }\n" +
			"  - { to: disputed, status: disputed }\n" +
			"  - { to: moved, evidence: [{ repo: r, path: f, line: 2, text: call }] }\n" +
			"  - { to: mixed, by: agent }\n  - { to: mixed, type: publishes }\n",
		"person": "repo: r\n",
	})
	s.write("r/f", "call\n\n")
	view := decode[model.GraphView](s, "graph", "show")
	for to, want := range map[string][2]bool{ // guessed, stale
		"person": {false, false}, "agent": {true, false}, "cited": {false, false}, "doubtful": {true, false}, "likely": {false, false},
		"old": {true, true}, "disputed": {true, true}, "moved": {false, true}, "mixed": {false, false},
	} {
		if e := edge(t, view, "a", to); e.Guessed != want[0] || e.Stale != want[1] {
			t.Errorf("a -> %s: guessed %v stale %v, want %v", to, e.Guessed, e.Stale, want)
		}
	}
	if a := node(t, view, "a"); a.Missing || a.External || !slices.Contains(a.NotRecorded, "logs") || slices.Contains(a.NotRecorded, "owners") {
		t.Errorf("a = %+v", a)
	}
	if n := node(t, view, "agent"); !n.Missing || n.External || n.NotRecorded != nil {
		t.Errorf("agent = %+v", n)
	}
	s.write("ctx/apps/likely.md", app("likely", ""))
	if n := node(t, decode[model.GraphView](s, "graph", "show"), "likely"); n.Missing || !n.External {
		t.Errorf("likely = %+v", n)
	}
}

// A repo the code graph is not current for makes what it says about its apps doubtful.
func TestGraphShowMarksEdgesOfStaleReposStale(t *testing.T) {
	repos := "repos:\n  r: { path: ../r }\n"
	s := graphOf(t, repos, map[string]string{
		"a": "repo: r\nlinks:\n  - { to: b }\n  - { to: c }\n  - { to: d, evidence: [{ repo: away, path: f }] }\n",
		"b": "repo: r\n", "c": "repo: away\n", "d": "repo: r\n", "e": "repo: away\nlinks: [{ to: a }]\n",
	})
	s.writeMode("bin/cbm", fakeGraph, 0o755)
	s.env = []string{"CSTL_CBM_BIN=" + s.abs("bin/cbm")}
	s.mkdir("r")
	s.ok("graph", "index")
	// `away` was never indexed.
	s.write("ctx/workspace.yml", repos+"  away: { path: ../nowhere }\n")
	view := decode[model.GraphView](s, "graph", "show")
	if view.Coverage == nil || !slices.Equal(view.Coverage.StaleRepos, []string{"away"}) {
		t.Fatalf("coverage = %+v", view.Coverage)
	}
	for _, c := range []struct {
		from, to string
		stale    bool
	}{{"a", "b", false}, {"a", "c", true}, {"a", "d", true}, {"e", "a", true}} {
		if e := edge(t, view, c.from, c.to); e.Stale != c.stale || e.Guessed {
			t.Errorf("%s -> %s: %+v, want stale %v", c.from, c.to, e, c.stale)
		}
	}
}

func TestGraphShowForOneApp(t *testing.T) {
	s := graphOf(t, "repos: {}\n", map[string]string{
		"a": "aliases: [alpha]\nlinks:\n  - { to: b }\n", "b": "links:\n  - { to: c }\n", "c": "links:\n  - { to: a }\n  - { to: d }\n",
		"d": "", "lonely": "",
	})
	view := decode[model.GraphView](s, "graph", "show", "alpha")
	var names, edges []string
	for _, n := range view.Nodes {
		names = append(names, n.Name)
	}
	for _, e := range view.Edges {
		edges = append(edges, e.From+">"+e.To)
	}
	if !slices.Equal(names, []string{"a", "b", "c"}) || !slices.Equal(edges, []string{"a>b", "c>a"}) {
		t.Errorf("nodes %v edges %v", names, edges)
	}
	if out := s.ok("graph", "show", "lonely"); !strings.Contains(out, `"nodes":[{"name":"lonely"`) || !strings.Contains(out, `"edges":[]`) {
		t.Errorf("lonely = %s", out)
	}
	if all := decode[model.GraphView](s, "graph", "show"); len(all.Nodes) != 5 {
		t.Errorf("nodes = %+v", all.Nodes)
	}
	assertContains(t, s.ok("graph", "show", "nope"), `"found":false`, `"reason":"unknown_app"`)
	s.fails("wrong number of arguments", "graph", "show", "a", "b")
}

func TestGraphShowCollapsesHubsUnlessFull(t *testing.T) {
	links := func(targets ...string) string {
		out := "links:\n"
		for _, to := range targets {
			out += "  - { to: " + to + " }\n"
		}
		return out
	}
	var eight []string
	for i := range 8 {
		eight = append(eight, fmt.Sprint("t", i))
	}
	apps := map[string]string{
		"hub": links(eight...) + "  - { to: guessed, by: agent }\n  - { to: old, status: stale }\n",
		"few": links(eight[:7]...),
	}
	for i := range 8 {
		apps[fmt.Sprint("c", i)] = links("sink")
	}
	s := graphOf(t, "repos: {}\n", apps)
	view := decode[model.GraphView](s, "graph", "show")
	want := []model.GraphHub{{App: "hub", Direction: "out", Apps: eight},
		{App: "sink", Direction: "in", Apps: []string{"c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7"}}}
	if !reflect.DeepEqual(view.Hubs, want) {
		t.Errorf("hubs = %+v", view.Hubs)
	}
	var left []string
	for _, e := range view.Edges {
		left = append(left, e.From+">"+e.To)
	}
	if !slices.Equal(left, []string{"few>t0", "few>t1", "few>t2", "few>t3", "few>t4", "few>t5", "few>t6", "hub>guessed", "hub>old"}) {
		t.Errorf("edges = %v", left)
	}
	for _, args := range [][]string{{"graph", "show", "--full"}, {"graph", "show", "hub"}} {
		if full := decode[model.GraphView](s, args...); full.Hubs != nil || len(full.Edges) < 10 {
			t.Errorf("%v: hubs %+v, %d edges", args, full.Hubs, len(full.Edges))
		}
	}
	mermaid := s.ok("graph", "show", "--format", "mermaid")
	assertContains(t, mermaid, `"8 apps: t0, t1, t2, t3, t4, t5, t6, t7"`, `"8 apps: c0, c1, c2, c3, c4, c5, c6, c7"`)
	// A member with nothing else to show is only named in its hub.
	if strings.Contains(mermaid, `["c0`) || !strings.Contains(mermaid, `["t0`) {
		t.Errorf("mermaid = %s", mermaid)
	}
}

// statement is every line a graph may be drawn with; a label cannot hold a quote, so it ends where it should.
var statement = regexp.MustCompile(`^(flowchart LR|  n\d+\["[^"]*"\]|  h\d+\(\["[^"]*"\]\)|  [nh]\d+ (-->|-\.->|-- "stale\?" -->|-\. "stale\?" \.->) [nh]\d+)$`)

func TestMermaidEscapesHostileNamesAndRedacts(t *testing.T) {
	const token = "ghp_abcdefghijklmnopqrstuvwxyz0123"
	s := graphOf(t, "repos: {}\n", map[string]string{"a": "links:\n" +
		"  - { to: 'x\"] --> evil[\"' }\n" +
		"  - { to: \"y\\nz --> w\\u2028v\", by: agent }\n" +
		"  - { to: \"" + token + "\", status: stale }\n" +
		"  - { to: '`<img src=x>` %%{init}%% #quot;', status: disputed, by: person }\n"})
	out := s.ok("graph", "show", "--format", "mermaid")
	lines := strings.Split(strings.TrimSuffix(out, "\n"), "\n")
	for _, line := range lines {
		if !statement.MatchString(line) {
			t.Errorf("not a statement: %q", line)
		}
	}
	// A header, five nodes and four edges.
	if len(lines) != 10 {
		t.Errorf("%d lines:\n%s", len(lines), out)
	}
	for _, unwanted := range []string{token, "<img", "%%", "`"} {
		if strings.Contains(out, unwanted) {
			t.Errorf("mermaid holds %q:\n%s", unwanted, out)
		}
	}
	assertContains(t, out, "[redacted]", "#35;quot#59;", "-.->", `-. "stale?" .->`)
	if json := s.ok("graph", "show"); strings.Contains(json, token) {
		t.Errorf("json leaks: %s", json)
	}
	s.fails("--format must be one of json, mermaid", "graph", "show", "--format", "svg")
	assertContains(t, s.ok("graph", "show", "nope", "--format", "mermaid"), `"found":false`)
}
