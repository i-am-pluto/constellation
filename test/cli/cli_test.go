package cli_test

import (
	"database/sql"
	"fmt"
	"maps"
	_ "modernc.org/sqlite"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"
)

func TestHelpSucceeds(t *testing.T) {
	s := newSandbox(t)
	for _, args := range [][]string{{}, {"help"}, {"--help"}, {"links", "-h"}} {
		assertContains(t, s.ok(args...), "usage: cstl")
	}
	first, _, _ := strings.Cut(s.ok("help", "graph", "index"), "\n")
	if first != "usage: cstl graph index [repo...]" {
		t.Errorf("help graph index starts with %q", first)
	}
}

func TestUsageMistakeSaysWhatIsWrongAndPrintsNoAnswer(t *testing.T) {
	newSandbox(t).failsAll([]mistake{
		{`(?s)unknown command "link".*links`, []string{"link", "orders"}},
		{`(?s)unknown command "graph".*graph index`, []string{"graph"}},
		{`usage: cstl app <name>`, []string{"app"}},
		{`usage: cstl apps`, []string{"apps", "orders"}},
		{`does not take --direction`, []string{"apps", "--direction", "in"}},
		{`in, out, both`, []string{"links", "orders", "--direction", "up"}},
		{`--out`, []string{"export-legacy"}},
	})
}

func TestHereNamesTheAppOfTheCurrentDirectory(t *testing.T) {
	s := newSandbox(t)
	s.mkdir("orders/src")
	s.mkdir("orders-old")
	s.write("ctx/workspace.yml", "repos:\n  orders: { path: \"~/orders\" }\n")
	s.symlink("orders/src", "link")
	for dir, want := range map[string]string{
		"orders/src": `"app":"orders"`, "link": `"app":"orders"`, "orders-old": `"app":null`,
	} {
		out := s.runIn(s.abs(dir), "here")
		repo := strings.Replace(want, "app", "repo", 1)
		if out.code != 0 || !strings.Contains(out.stdout, want) || !strings.Contains(out.stdout, repo) {
			t.Errorf("here in %s: exit %d %s%s, want %s and %s", dir, out.code, out.stdout, out.stderr, want, repo)
		}
	}
}

func TestLinksCiteEvidenceWithTheDirectoryOfItsRepo(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "repos:\n  orders: { path: code/orders }\n")
	s.write("ctx/apps/cited.md",
		"---\nname: cited\nlinks:\n  - { to: orders, evidence: [{ repo: orders, path: app.py, line: 1 }] }\n---\n")
	if out := s.ok("links", "cited"); strings.Count(strings.TrimSpace(out), "\n") != 0 {
		t.Errorf("answer is not compact: %s", out)
	}
	got := decode[struct{ Repos map[string]string }](s, "links", "cited").Repos
	if want := map[string]string{"orders": s.abs("ctx/code/orders")}; !maps.Equal(got, want) {
		t.Errorf("repos = %v, want %v", got, want)
	}
}

func TestHowPrintsTheMatchItsSkillPathsAndCitedRepos(t *testing.T) {
	s := newSandbox(t)
	answer := decode[struct {
		Matches []struct{ Skills []struct{ Path string } }
		Repos   map[string]string
	}](s, "how", "orders", "payments")
	if len(answer.Matches) == 0 || len(answer.Matches[0].Skills) == 0 {
		t.Fatalf("no skill in %+v", answer)
	}
	if want := s.abs("ctx/skills/charges-client/SKILL.md"); answer.Matches[0].Skills[0].Path != want {
		t.Errorf("skill path = %q, want %q", answer.Matches[0].Skills[0].Path, want)
	}
	if got := slices.Collect(maps.Keys(answer.Repos)); !slices.Equal(got, []string{"orders"}) {
		t.Errorf("repos = %v, want orders", got)
	}
}

func TestTraversalNameIsJustAnUnknownApp(t *testing.T) {
	s := newSandbox(t)
	s.write("secret.md", "---\nname: secret\ndescription: outside-the-context\n---\n")
	for _, app := range []string{"../secret", "../../secret", s.abs("secret"), "orders/../orders", "__proto__"} {
		for _, command := range []string{"app", "links"} {
			out := s.ok(command, app)
			if !strings.Contains(out, `"found":false`) || strings.Contains(out, "outside-the-context") {
				t.Errorf("%s %s = %s", command, app, out)
			}
		}
	}
}

func TestCorruptIndexIsNamedInTheError(t *testing.T) {
	s := newSandbox(t)
	s.write("index.db", strings.Repeat("not a database", 100))
	s.fails(regexp.QuoteMeta(s.db), "apps")
}

func TestWriterHoldingTheIndexOnlyFailsAQuestionThatNeedsAReindex(t *testing.T) {
	s := newSandbox(t)
	s.ok("apps")
	holdWriteLock(t, s.db)
	s.ok("apps") // an up to date index still answers
	s.write("ctx/apps/new.md", "---\nname: new\n---\n")
	s.fails(regexp.QuoteMeta(s.db), "apps")
}

func holdWriteLock(t *testing.T, file string) {
	t.Helper()
	db, err := sql.Open("sqlite", file)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	db.SetMaxOpenConns(1)
	if _, err := db.Exec("BEGIN IMMEDIATE"); err != nil {
		t.Fatal(err)
	}
}

func TestCheckNamesListedSkillsThatHaveNoFile(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", s.read("ctx/workspace.yml")+
		"connectors:\n  opensearch:\n    skills: [{ do: query, skill: opensearch-basics, when: any query }]\n")
	names := []string{"charges-client", "trace-checkout", "opensearch-errors", "opensearch-basics"}
	if err := os.RemoveAll(s.abs("ctx/skills")); err != nil {
		t.Fatal(err)
	}
	for _, name := range names {
		s.checkReports("skills/" + name + "/SKILL.md")
	}
	for _, name := range names {
		s.write("ctx/skills/"+name+"/SKILL.md", "# skill\n")
	}
	s.ok("check")
}

func TestCommandMustComeFirst(t *testing.T) {
	s := installSandbox(t)
	s.failsAll([]mistake{
		{`the command comes first.*\n.*usage: cstl install`, []string{"--context", s.context, "install", "skill", "charges-client"}},
		{`the command comes first`, []string{"--context=" + s.context, "install", "skill", "charges-client"}},
		{`the command comes first`, []string{"--", "install", "skill", "charges-client"}},
		{`the command comes first`, []string{"--force", "install", "plugin", "public"}},
		{`the command comes first`, []string{"graph", "--context", s.context, "index"}},
	})
	if s.exists(".claude") {
		t.Error("something was written")
	}
	s.assertNoCalls()
	for _, args := range [][]string{{"--help", "install"}, {"-h", "install"}} {
		assertContains(t, s.ok(args...), "usage: cstl install")
	}
}

func TestAnswersNameTheContext(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", s.read("ctx/workspace.yml"))
	for _, command := range []string{"here", "check"} {
		got := decode[struct{ Context string }](s, command).Context
		if got != s.context {
			t.Errorf("%s: context = %q, want %q", command, got, s.context)
		}
	}
}

func TestParallelReindexNoBusy(t *testing.T) {
	s := newSandbox(t)
	for i := range 500 {
		s.write(fmt.Sprintf("ctx/apps/a%d.md", i), fmt.Sprintf("---\nname: a%d\nlinks: [{ to: orders }]\n---\n%s", i, strings.Repeat("words ", 1000)))
	}
	s.ok("apps")
	s.write("ctx/apps/late.md", "---\nname: late\n---\n")
	var commands [][]string
	for range 40 {
		commands = append(commands, []string{"app", "late"})
	}
	if n := s.atOnce(commands...); n != 40 {
		t.Errorf("%d of 40 questions succeeded", n)
	}
}

func TestDashValues(t *testing.T) {
	s := newSandbox(t)
	if body := s.task("add", "x", "--body", "- [ ] a").Body; body != "- [ ] a\n" {
		t.Errorf("body = %q", body)
	}
	for i, args := range [][]string{{"--note", "-x"}, {"--note=-x"}} {
		status := []string{"review", "done"}[i]
		if body := s.task(append([]string{"move", "T-1", status}, args...)...).Body; !strings.HasSuffix(body, "- -x\n") {
			t.Errorf("body = %q", body)
		}
	}
	assertContains(t, s.ok("role", "add", "flags", "--description", "- y"), `"description":"- y"`)
	s.fails("argument missing", "task", "move", "T-1", "todo", "--note")
}
