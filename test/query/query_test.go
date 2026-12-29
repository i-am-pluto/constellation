package query_test

import (
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"

	"constellation/internal/model"
	. "constellation/internal/service/query"
)

const badNote = "1 files have errors; run cstl check"

var indexedAt = time.Date(2026, 12, 29, 0, 0, 0, 0, time.UTC)

// files maps a path in the context to what is written there; a "+" prefix appends.
type files map[string]string

func (f files) writeTo(t *testing.T, dir string) {
	t.Helper()
	for name, text := range f {
		path, appending := strings.CutPrefix(name, "+")
		path = filepath.Join(dir, path)
		if appending {
			old, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			text = string(old) + text
		}
		if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

// setup is a fresh index over a copy of the fixture context with `changes` applied.
func setup(t *testing.T, changes files) *Index {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, "ctx")
	if err := os.CopyFS(dir, os.DirFS("../../testdata/ctx")); err != nil {
		t.Fatal(err)
	}
	changes.writeTo(t, dir)
	t.Setenv("HOME", root)
	t.Setenv(model.EnvDatabase, filepath.Join(root, "db/index.db"))
	x := open(t, dir)
	refresh(t, x)
	return x
}

func open(t *testing.T, dir string) *Index {
	t.Helper()
	x, err := Open(dir)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { x.Close() })
	return x
}

func refresh(t *testing.T, x *Index) {
	t.Helper()
	if err := x.ReindexIfStale(); err != nil {
		t.Fatal(err)
	}
}

// answered asserts the kind of answer a question gave.
func answered[T any](t *testing.T) func(any, error) T {
	return func(out any, err error) T {
		t.Helper()
		answer, ok := out.(T)
		if err != nil || !ok {
			t.Fatalf("answer = %#v, error %v; want %T", out, err, answer)
		}
		return answer
	}
}

func links(t *testing.T, x *Index, name, direction string) *model.LinkAnswer {
	t.Helper()
	return answered[*model.LinkAnswer](t)(x.Links(name, direction))
}

func callers(t *testing.T, x *Index, name string) []string {
	t.Helper()
	out := []string{}
	for _, l := range links(t, x, name, "in").Links {
		out = append(out, l.From)
	}
	return out
}

func saveGraph(t *testing.T, x *Index, found ...model.GraphLink) {
	t.Helper()
	// The fixture repos have no git directory, so each is at the commit "".
	heads := map[string]string{"orders": "", "payments": "", "web-checkout": ""}
	if err := x.SaveGraphLinks(found, indexedAt, heads); err != nil {
		t.Fatal(err)
	}
}

func codeLink(src, dst string, line int) model.GraphLink {
	return model.GraphLink{Src: src, Dst: dst, Type: "calls", Via: "POST /orders",
		Evidence: []model.Evidence{{Repo: src, Path: "app.py", Line: &line}}}
}

func search(t *testing.T, x *Index, query string) model.SearchAnswer {
	t.Helper()
	answer, err := x.Search(query)
	if err != nil {
		t.Fatalf("Search(%q): %v", query, err)
	}
	return answer
}

func hasHit(answer model.SearchAnswer, ref string) bool {
	return slices.ContainsFunc(answer.Hits, func(h model.Hit) bool { return h.Ref == ref })
}

func want(t *testing.T, got, expected any) {
	t.Helper()
	if !reflect.DeepEqual(got, expected) {
		t.Errorf("got %#v, want %#v", got, expected)
	}
}

func TestWhoCallsOrders(t *testing.T) {
	x := setup(t, nil)
	var in [][4]string
	for _, r := range links(t, x, "orders", "in").Links {
		in = append(in, [4]string{r.From, r.To, r.Type, r.FoundIn})
	}
	want(t, in, [][4]string{{"web-checkout", "orders", "calls", "context"}})
	out := links(t, x, "orders", "out").Links
	if len(out) != 1 || out[0].To != "payments" {
		t.Errorf("out = %+v", out)
	}
	want(t, len(links(t, x, "orders", "both").Links), 2)
}

func TestNamesIgnoreCaseAndFollowAliases(t *testing.T) {
	x := setup(t, nil)
	for _, name := range []string{"Orders", "order-service", "ORDER-SERVICE"} {
		want(t, answered[*model.AppAnswer](t)(x.GetApp(name)).App.Name, "orders")
		want(t, links(t, x, name, "in").App, "orders")
	}
}

func TestLinkWrittenWithAliasReachesTheApp(t *testing.T) {
	x := setup(t, files{"apps/mobile.md": "---\nname: mobile\nlinks:\n  - to: Order-Service\n---\n"})
	want(t, callers(t, x, "orders"), []string{"mobile", "web-checkout"})
}

func TestUnknownNameIsNotAnEmptyAnswer(t *testing.T) {
	x := setup(t, nil)
	for _, ask := range []func() (any, error){
		func() (any, error) { return x.Links("ordres", "in") },
		func() (any, error) { return x.GetApp("ordres") },
	} {
		answer := answered[*model.NotFound](t)(ask())
		if answer.Found || answer.Asked != "ordres" || !slices.Contains(answer.Suggestions, "orders") {
			t.Errorf("answer = %+v", answer)
		}
	}
}

func TestEditIsPickedUp(t *testing.T) {
	x := setup(t, nil)
	file := filepath.Join(x.ContextDir, "apps/payments.md")
	text, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	edited := strings.Replace(string(text), "name: payments", "name: payments\nlinks:\n  - to: orders", 1)
	files{"apps/payments.md": edited}.writeTo(t, x.ContextDir)
	refresh(t, x)
	want(t, callers(t, x, "orders"), []string{"payments", "web-checkout"})
}

func TestBadFileIsNotedOnEveryAnswer(t *testing.T) {
	x := setup(t, files{"apps/broken.md": "---\nname: [broken\n---\n"})
	answer := links(t, x, "orders", "in")
	if len(answer.Links) != 1 || !slices.Contains(answer.Warnings, badNote) {
		t.Errorf("links = %+v", answer)
	}
	apps, err := x.ListApps()
	if err != nil || len(apps.Apps) != 3 || !slices.Contains(apps.Warnings, badNote) {
		t.Errorf("apps = %+v, %v", apps, err)
	}
	broken := answered[*model.NotFound](t)(x.Links("broken", "in"))
	if !slices.Contains(broken.Warnings, badNote) {
		t.Errorf("warnings = %v", broken.Warnings)
	}
}

func TestCoverageSaysWhetherCodeWasIndexed(t *testing.T) {
	x := setup(t, nil)
	want(t, *links(t, x, "orders", "in").Coverage, model.Coverage{Graph: "never"})
	saveGraph(t, x)
	want(t, *links(t, x, "orders", "in").Coverage, model.Coverage{Graph: "fresh", IndexedAt: "2026-12-29T00:00:00.000Z"})
}

func TestGraphAndFileLinksMergeAndSurviveReindex(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x, codeLink("web-checkout", "orders", 7), codeLink("payments", "orders", 3))
	files{"+apps/payments.md": "\nedited\n"}.writeTo(t, x.ContextDir)
	refresh(t, x)
	if _, err := x.Reindex(); err != nil {
		t.Fatal(err)
	}
	type row struct {
		from, origin, by string
		lines            []int
	}
	var got []row
	for _, r := range links(t, x, "orders", "in").Links {
		var lines []int
		for _, e := range r.Evidence {
			lines = append(lines, *e.Line)
		}
		got = append(got, row{r.From, r.FoundIn, r.By, lines})
	}
	want(t, got, []row{{"payments", "code", "scanner", []int{3}}, {"web-checkout", "context", "person", []int{7}}})
}

func TestSavingGraphLinksReplacesTheEarlierSet(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x, codeLink("payments", "orders", 3))
	saveGraph(t, x)
	want(t, callers(t, x, "orders"), []string{"web-checkout"})
}

func TestHostileSearchDoesNotFail(t *testing.T) {
	x := setup(t, nil)
	for _, query := range []string{"db", "a-b", `"`, "OR", "%", "_", `\`, `a"b"c`, "NEAR(", "x\x00yz", "", "   "} {
		search(t, x, query)
	}
	want(t, search(t, x, "%").Hits, []model.Hit{})
	if !hasHit(search(t, x, "pay"), "payments") {
		t.Error("pay does not find payments")
	}
	if !hasHit(search(t, x, "OR"), "orders") {
		t.Error("short words no longer match")
	}
}

func TestSearchSaysThatAFileWasSkipped(t *testing.T) {
	x := setup(t, files{"apps/broken.md": "---\nname: [broken\n---\n"})
	answer := search(t, x, "nothing-has-this")
	if len(answer.Hits) != 0 || !slices.Contains(answer.Warnings, badNote) {
		t.Errorf("answer = %+v", answer)
	}
}

func TestReindexElsewhereCannotSplitOneAnswer(t *testing.T) {
	x := setup(t, nil)
	other := open(t, x.ContextDir)
	added := false
	// Between reading the apps and reading their aliases, an app with an alias appears.
	x.BeforeQuery = func(query string) {
		if added || !strings.Contains(query, "FROM aliases") {
			return
		}
		added = true
		files{"apps/late.md": "---\nname: late\naliases: [later]\n---\n"}.writeTo(t, x.ContextDir)
		refresh(t, other)
	}
	want(t, callers(t, x, "orders"), []string{"web-checkout"})
	if !added {
		t.Fatal("the other index never wrote")
	}
	want(t, answered[*model.AppAnswer](t)(x.GetApp("later")).App.Name, "late")
}

func TestSharedRepoIsNoted(t *testing.T) {
	x := setup(t, files{"apps/worker.md": "---\nname: worker\nrepo: orders\n---\n"})
	saveGraph(t, x)
	if notes := links(t, x, "orders", "in").Warnings; !strings.Contains(strings.Join(notes, ";"), "same repo") {
		t.Errorf("warnings = %v", notes)
	}
	want(t, links(t, x, "payments", "in").Warnings, []string(nil))
}
