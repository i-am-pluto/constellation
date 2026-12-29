package graph_test

import (
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"constellation/internal/model"
	. "constellation/internal/service/graph"
	"constellation/internal/service/query"
	"constellation/internal/store/codegraph"
	"constellation/internal/store/repo"
)

const (
	recordedPrefix = "cstl-rec00000-"
)

func recording(t *testing.T, name string) string {
	t.Helper()
	text, err := os.ReadFile(filepath.Join("../../testdata/cbm", name))
	if err != nil {
		t.Fatal(err)
	}
	return string(text)
}

// shop is a copy of the two-repo fixture with a fresh index over its context.
func shop(t *testing.T) (root string, x *query.Index) {
	t.Helper()
	root = t.TempDir()
	if err := os.CopyFS(root, os.DirFS("../../testdata/shop")); err != nil {
		t.Fatal(err)
	}
	t.Setenv("HOME", root)
	t.Setenv(model.EnvDatabase, filepath.Join(root, "db/index.db"))
	return root, open(t, filepath.Join(root, "ctx"))
}

func open(t *testing.T, dir string) *query.Index {
	t.Helper()
	x, err := query.Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { x.Close() })
	refresh(t, x)
	return x
}

func refresh(t *testing.T, x *query.Index) {
	t.Helper()
	if err := x.ReindexIfStale(); err != nil {
		t.Fatal(err)
	}
}

func write(t *testing.T, file, text string) {
	t.Helper()
	if err := os.WriteFile(file, []byte(text), 0o755); err != nil {
		t.Fatal(err)
	}
}

// replay answers with the recorded outputs under this context's project names.
// `broken` makes one repo's indexing fail.
type replay struct {
	calls [][]string
	exec  codegraph.Exec
}

func flag(args []string, name string) string {
	if i := slices.Index(args, name); i >= 0 && i+1 < len(args) {
		return args[i+1]
	}
	return ""
}

func newReplay(t *testing.T, x *query.Index, broken string) *replay {
	t.Helper()
	prefix, err := ProjectName(x.ContextDir, "")
	if err != nil {
		t.Fatal(err)
	}
	r := &replay{}
	r.exec = func(args []string) (string, error) {
		r.calls = append(r.calls, args)
		kind, project := "query", flag(args, "--project")
		if args[1] != "query_graph" {
			kind, project = "cross", flag(args, "--name")
			if flag(args, "--mode") == "fast" {
				kind = "index"
			}
		}
		key := strings.TrimPrefix(project, prefix)
		if key == broken {
			return "", errors.New("codebase-memory-mcp failed (1): boom")
		}
		return strings.ReplaceAll(recording(t, kind+"-"+key+".json"), recordedPrefix, prefix), nil
	}
	return r
}

func indexGraph(t *testing.T, x *query.Index, run codegraph.Exec) model.GraphResult {
	t.Helper()
	result, err := Index(x, run, nil)
	if err != nil {
		t.Fatal(err)
	}
	return result
}

// indexed is a shop whose graph has been indexed once.
func indexed(t *testing.T) (root string, x *query.Index) {
	t.Helper()
	root, x = shop(t)
	indexGraph(t, x, newReplay(t, x, "").exec)
	return root, x
}

func callsToOrders(t *testing.T, x *query.Index) *model.LinkAnswer {
	t.Helper()
	out, err := x.Links("orders", "in")
	answer, ok := out.(*model.LinkAnswer)
	if err != nil || !ok {
		t.Fatalf("links = %#v, %v", out, err)
	}
	return answer
}

// incoming is each link into orders as "from type origin evidence...".
func incoming(t *testing.T, x *query.Index) []string {
	t.Helper()
	out := []string{}
	for _, l := range callsToOrders(t, x).Links {
		parts := []string{l.From, l.Type, l.FoundIn}
		for _, e := range l.Evidence {
			at := e.Repo + "/" + e.Path
			if e.Line != nil {
				at += ":" + strconv.Itoa(*e.Line)
			}
			parts = append(parts, at)
		}
		out = append(out, strings.Join(parts, " "))
	}
	return out
}

func want(t *testing.T, got, expected any) {
	t.Helper()
	if !reflect.DeepEqual(got, expected) {
		t.Errorf("got %#v, want %#v", got, expected)
	}
}

func TestParsesRecordedCrossLink(t *testing.T) {
	var raw []model.RawLink
	for _, key := range []string{"orders", "web-checkout"} {
		links, err := codegraph.ParseCrossLinks(recording(t, "query-"+key+".json"))
		if err != nil {
			t.Fatal(err)
		}
		raw = append(raw, links...)
	}
	want(t, raw, []model.RawLink{{
		Relation: "CROSS_HTTP_CALLS", FromProject: recordedPrefix + "web-checkout", FromPath: "app.py", FromLine: 4,
		ToProject: recordedPrefix + "orders", ToPath: "app.py", Route: "POST http://orders:8000/orders",
	}})
}

func TestUnreadableOrPartialQueryOutputIsAnError(t *testing.T) {
	for _, out := range []string{"", "segfault", `{"error":"x"}`, `{"rows":[["a"]]}`, `{"rows":[],"has_more":true}`} {
		if _, err := codegraph.ParseCrossLinks(out); err == nil || !strings.Contains(err.Error(), "codebase-memory-mcp") {
			t.Errorf("ParseCrossLinks(%q) error = %v", out, err)
		}
	}
}

func TestRecordedIndexReplaysIntoAGraphLink(t *testing.T) {
	_, x := shop(t)
	r := newReplay(t, x, "")
	want(t, indexGraph(t, x, r.exec), model.GraphResult{Indexed: []string{"orders", "web-checkout"}, Failed: []model.RepoFailure{}, Links: 1})
	want(t, incoming(t, x), []string{"web-checkout calls graph web-checkout/app.py:4"})
	if len(r.calls) == 0 {
		t.Fatal("the tool was never called")
	}
	for _, args := range r.calls {
		if slices.Contains(args, "install") || slices.Contains(args, "*") {
			t.Errorf("forbidden argument in %q", args)
		}
	}
}

func monorepoApp(t *testing.T, name, path string) model.App {
	t.Helper()
	text := "---\nname: " + name + "\nrepo: mono\n"
	if path != "" {
		text += "path: " + path + "\n"
	}
	app, err := repo.ParseApp(name+".md", text+"---\n")
	if err != nil {
		t.Fatal(err)
	}
	return app
}

func TestMonorepoMapping(t *testing.T) {
	apps := []model.App{monorepoApp(t, "root", "."), monorepoApp(t, "web", "./services/web/"), monorepoApp(t, "admin", "services/web/admin")}
	const prefix, project = "p-", "p-mono"
	raw := func(from, to string) model.RawLink {
		return model.RawLink{Relation: "CROSS_ASYNC_CALLS", FromProject: project, FromPath: from, ToProject: project, ToPath: to, Route: "q"}
	}
	foreign := raw("a.py", "b.py")
	foreign.FromProject = "cstl-ffffffff-other"
	var got []string
	for _, l := range ToGraphLinks([]model.RawLink{
		raw("services/web/admin/a.py", "services/web/b.py"),
		raw("services/webhooks/a.py", "services/web/b.py"),
		raw("services/web/a.py", "services/web/b.py"), // self link
		foreign,
	}, prefix, apps) {
		got = append(got, l.Src+" "+l.Dst+" "+l.Type)
	}
	want(t, got, []string{"admin web async_calls", "root web async_calls"})
	// No path matches and there are several apps: the repo key stands in.
	want(t, ToGraphLinks([]model.RawLink{raw("x.py", "services/web/b.py")}, prefix, apps[1:])[0].Src, "mono")
}

func TestOneRepoFailingKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	result := indexGraph(t, x, newReplay(t, x, "orders").exec)
	want(t, result.Indexed, []string{"web-checkout"})
	if len(result.Failed) != 1 || result.Failed[0].Repo != "orders" {
		t.Errorf("failed = %+v", result.Failed)
	}
	want(t, result.Links, 1)
	want(t, len(incoming(t, x)), 1)
}

func TestFailedFirstRunLeavesTheGraphNeverIndexed(t *testing.T) {
	_, x := shop(t)
	want(t, indexGraph(t, x, newReplay(t, x, "orders").exec).Links, 0)
	want(t, coverage(t, x).Graph, "never")
}

func TestRepoWithoutAPathFails(t *testing.T) {
	_, x := shop(t)
	write(t, filepath.Join(x.ContextDir, "workspace.yml"), "repos:\n  orders: {}\n  web-checkout: { path: ../web-checkout }\n")
	result := indexGraph(t, x, newReplay(t, x, "").exec)
	want(t, result.Failed, []model.RepoFailure{{Repo: "orders", Error: "no path for repo orders"}})
	want(t, result.Indexed, []string{"web-checkout"})
}

func TestCorruptWorkspaceKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	write(t, filepath.Join(x.ContextDir, "workspace.yml"), "repos: [\n")
	_, err := Index(x, newReplay(t, x, "").exec, nil)
	if err == nil || !strings.Contains(err.Error(), "workspace.yml") {
		t.Errorf("error = %v", err)
	}
	want(t, len(incoming(t, x)), 1)
}

func TestGarbageFromTheToolKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	result := indexGraph(t, x, func([]string) (string, error) { return "not json", nil })
	want(t, len(result.Failed), 2)
	want(t, len(incoming(t, x)), 1)
}

func TestRepoKeyThatIsAPathIsRefused(t *testing.T) {
	_, x := shop(t)
	write(t, filepath.Join(x.ContextDir, "workspace.yml"),
		"repos:\n  ../../evil: { path: ../orders }\n  web-checkout: { path: ../web-checkout }\n")
	r := newReplay(t, x, "")
	result := indexGraph(t, x, r.exec)
	if len(result.Failed) == 0 || result.Failed[0].Repo != "../../evil" {
		t.Errorf("failed = %+v", result.Failed)
	}
	for _, args := range r.calls {
		if strings.Contains(flag(args, "--name"), "evil") {
			t.Errorf("the tool saw the key: %q", args)
		}
	}
	want(t, result.Links, 0)
}

func TestBrokenAppFileKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	orders := filepath.Join(x.ContextDir, "apps/orders.md")
	write(t, orders, "---\nname: [broken\n---\n")
	_, err := Index(x, newReplay(t, x, "").exec, nil)
	if err == nil || !strings.Contains(err.Error(), "apps/orders.md") {
		t.Errorf("error = %v", err)
	}
	write(t, orders, "---\nname: orders\nrepo: orders\n---\n")
	refresh(t, x)
	want(t, incoming(t, x), []string{"web-checkout calls graph web-checkout/app.py:4"})
}

func TestLinkedAppsDirectoryKeepsThePreviousLinks(t *testing.T) {
	root, x := indexed(t)
	apps, moved := filepath.Join(x.ContextDir, "apps"), filepath.Join(root, "moved-apps")
	if err := os.Rename(apps, moved); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(moved, apps); err != nil {
		t.Fatal(err)
	}
	_, err := Index(x, newReplay(t, x, "").exec, nil)
	if err == nil || !strings.Contains(err.Error(), "apps: is a link") {
		t.Errorf("error = %v", err)
	}
	if err := os.Remove(apps); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(moved, apps); err != nil {
		t.Fatal(err)
	}
	refresh(t, x)
	want(t, incoming(t, x), []string{"web-checkout calls graph web-checkout/app.py:4"})
}

func TestSharedDatabaseDoesNotMixGraphs(t *testing.T) {
	root, x := indexed(t)
	dir := filepath.Join(root, "other")
	if err := os.CopyFS(dir, os.DirFS(x.ContextDir)); err != nil {
		t.Fatal(err)
	}
	answer := callsToOrders(t, open(t, dir))
	want(t, answer.Coverage.Graph, "never")
	for _, l := range answer.Links {
		if l.FoundIn != "file" {
			t.Errorf("link from another context: %+v", l)
		}
	}
}

// fakeBinary is a shell script standing in for the tool; `answers` makes it report the pinned version.
func fakeBinary(t *testing.T, body string, answers bool) string {
	t.Helper()
	script := "#!/bin/sh\n"
	if answers {
		script += "if [ \"$1\" = --version ]; then echo \"codebase-memory-mcp 0.13.0\"; exit 0; fi\n"
	}
	file := filepath.Join(t.TempDir(), "cbm")
	write(t, file, script+body+"\n")
	return file
}

func TestConnectRefusesAMissingOrWrongBinary(t *testing.T) {
	empty := t.TempDir()
	for name, c := range map[string]struct{ bin, path, want string }{
		"not on PATH":   {"", empty, "CSTL_CBM_BIN"},
		"absent file":   {filepath.Join(empty, "absent"), "", "CSTL_CBM_BIN"},
		"old version":   {fakeBinary(t, `echo "codebase-memory-mcp 0.12.0"`, false), "", `0\.12\.0.*0\.13\.0`},
		"another thing": {fakeBinary(t, "echo nonsense", false), "", `0\.13\.0`},
	} {
		t.Run(name, func(t *testing.T) {
			t.Setenv(model.EnvGraphBin, c.bin)
			if c.path != "" {
				t.Setenv("PATH", c.path)
			}
			if _, err := codegraph.Connect(5 * time.Second); err == nil || !regexp.MustCompile(c.want).MatchString(err.Error()) {
				t.Errorf("error = %v, want %q", err, c.want)
			}
		})
	}
}

func connect(t *testing.T, body string, timeout time.Duration) codegraph.Exec {
	t.Helper()
	t.Setenv(model.EnvGraphBin, fakeBinary(t, body, true))
	run, err := codegraph.Connect(timeout)
	if err != nil {
		t.Fatal(err)
	}
	return run
}

func TestCrashingBinaryErrorIsRedacted(t *testing.T) {
	run := connect(t, `echo "password=hunter2 ghp_abcdefghijklmnopqrstuvwx" >&2; exit 3`, 5*time.Second)
	_, err := run([]string{"cli"})
	if err == nil || !strings.Contains(err.Error(), "failed (3)") || regexp.MustCompile(`hunter2|ghp_`).MatchString(err.Error()) {
		t.Errorf("error = %v", err)
	}
}

func TestHungBinaryTimesOutAndKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	run := connect(t, "exec sleep 30", 500*time.Millisecond)
	if _, err := run([]string{"cli"}); err == nil || !strings.Contains(err.Error(), "did not finish") {
		t.Errorf("error = %v", err)
	}
	result := indexGraph(t, x, run)
	want(t, len(result.Failed), 2)
	want(t, result.Links, 1)
}

func TestCrashingOrGarbageBinaryKeepsThePreviousLinks(t *testing.T) {
	_, x := indexed(t)
	for _, body := range []string{`echo "token=hunter22abc" >&2; kill -SEGV $$`, `echo "<html>token=hunter22abc"`} {
		result := indexGraph(t, x, connect(t, body, 5*time.Second))
		want(t, len(result.Failed), 2)
		for _, f := range result.Failed {
			if strings.Contains(f.Error, "hunter22") {
				t.Errorf("leaked: %s", f.Error)
			}
		}
		want(t, incoming(t, x), []string{"web-checkout calls graph web-checkout/app.py:4"})
	}
}

func coverage(t *testing.T, x *query.Index) model.Coverage {
	t.Helper()
	return *callsToOrders(t, x).Coverage
}

func TestCoverageStaleAfterCommit(t *testing.T) {
	root, x := shop(t)
	commit := func(sha string) {
		for name, text := range map[string]string{".git/HEAD": "ref: refs/heads/main\n", ".git/refs/heads/main": sha + "\n"} {
			file := filepath.Join(root, "orders", name)
			if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
				t.Fatal(err)
			}
			write(t, file, text)
		}
	}
	commit("aaaa")
	want(t, coverage(t, x), model.Coverage{Graph: "never"})

	indexGraph(t, x, newReplay(t, x, "").exec)
	if got := coverage(t, x); got.Graph != "fresh" || got.IndexedAt == "" || got.StaleRepos != nil {
		t.Errorf("coverage = %+v", got)
	}

	commit("bbbb")
	if got := coverage(t, x); got.Graph != "stale" || !slices.Equal(got.StaleRepos, []string{"orders"}) {
		t.Errorf("coverage after a commit = %+v", got)
	}

	// Indexing only the other repo leaves this one as old as it was.
	if _, err := Index(x, newReplay(t, x, "").exec, []string{"web-checkout"}); err != nil {
		t.Fatal(err)
	}
	want(t, coverage(t, x).StaleRepos, []string{"orders"})

	// A packed ref is the same commit.
	indexGraph(t, x, newReplay(t, x, "").exec)
	if err := os.Remove(filepath.Join(root, "orders/.git/refs/heads/main")); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(root, "orders/.git/packed-refs"), "# pack-refs\nbbbb refs/heads/main\n")
	want(t, coverage(t, x).Graph, "fresh")
}
