package cli_test

import (
	"fmt"
	"strings"
	"sync"
	"testing"
)

func TestReopenedTaskClaims(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	s.ok("task", "claim", "T-1", "--as", "ann")
	s.ok("task", "move", "T-1", "done")
	// Reopened into a working column, it is still the claimant's.
	s.ok("task", "move", "T-1", "in_progress")
	s.fails("T-1 is claimed by ann", "task", "claim", "T-1", "--as", "bob")
	s.task("claim", "T-1", "--as", "ann")
	// Back in the first column it is anyone's.
	s.ok("task", "move", "T-1", "todo")
	if got := s.task("claim", "T-1", "--as", "bob"); got.ClaimedBy != "bob" || got.Status != "in_progress" {
		t.Errorf("claimed again = %+v", got)
	}
}

// A name that YAML would read as something else must stay the same name, or a retry is refused.
func TestClaimantNamesSurviveTheFile(t *testing.T) {
	s := newSandbox(t)
	for i, name := range []string{"123", "true", "null", "~", "a: b", "-x", "[x]", "*a", "2026-01-01", "two\nlines"} {
		id := fmt.Sprintf("T-%d", i+1)
		s.ok("task", "add", "x")
		s.ok("task", "claim", id, "--as", name)
		if got := s.task("claim", id, "--as", name).ClaimedBy; got != name {
			t.Errorf("claimed_by = %q, want %q", got, name)
		}
	}
}

func TestAddsAcrossIndexesTakeDifferentIDs(t *testing.T) {
	s := newSandbox(t)
	other := *s
	other.db = s.abs("other.db")
	s.ok("apps")
	other.ok("apps")
	ids := make([]string, 30)
	var wg sync.WaitGroup
	for i := range ids {
		wg.Go(func() {
			from := []*sandbox{s, &other}[i%2]
			out, err := from.exec(s.root, "task", "add", fmt.Sprint("job ", i))
			if err != nil || out.code != 0 {
				t.Errorf("add %d: exit %d %v %s", i, out.code, err, out.stderr)
				return
			}
			ids[i], _, _ = strings.Cut(strings.TrimPrefix(out.stdout, `{"task":{"id":"`), `"`)
		})
	}
	wg.Wait()
	seen := map[string]bool{}
	for _, id := range ids {
		if seen[id] {
			t.Errorf("%s was given twice: %v", id, ids)
		}
		seen[id] = true
	}
}

func TestLinkedLockFileIsRefused(t *testing.T) {
	s := newSandbox(t)
	s.write("victim", "keep")
	s.symlink("victim", "ctx/.cstl.lock")
	s.fails(`\.cstl\.lock: is a link`, "task", "add", "x")
	if out := s.run("task", "add", "x"); !strings.Contains(out.stderr, `"code":"invalid_file"`) {
		t.Errorf("exit %d: %s", out.code, out.stderr)
	}
	if got := s.read("victim"); got != "keep" {
		t.Errorf("victim = %q", got)
	}
}

// Every command that rewrites a file starts from what is written, not from what is answered.
func TestRewritesKeepWhatWasWritten(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/skills/s/SKILL.md", "# s\n")
	s.write("ctx/workspace.yml", "repos: {}\nroles:\n  - { name: logs, description: \"password=KEEP1\", skills: [{ do: q, skill: s, when: \"token=KEEP2\" }] }\n"+
		"statuses: [todo, doing, done]\nconnectors:\n  db: { api_key: KEEP3 }\n")
	s.write("ctx/tasks/T-1.md", "---\ntitle: password=KEEP4\n---\napi_key=KEEP5\n")
	for _, args := range [][]string{
		{"role", "add", "extra"},
		{"role", "attach", "extra", "s", "--do", "q", "--when", "password=KEEP6"},
		{"role", "rename", "logs", "applogs"},
		{"status", "rename", "doing", "active"},
		{"task", "claim", "T-1", "--as", "ann"},
		{"task", "move", "T-1", "done", "--note", "token=KEEP7"},
		{"status", "remove", "done", "--to", "todo"},
	} {
		if out := s.ok(args...); strings.Contains(out, "KEEP") {
			t.Errorf("%v shows a secret: %s", args, out)
		}
	}
	all := s.read("ctx/workspace.yml") + s.read("ctx/tasks/T-1.md")
	assertContains(t, all, "password=KEEP1", "token=KEEP2", "KEEP3", "password=KEEP4", "api_key=KEEP5", "password=KEEP6", "token=KEEP7")
	if strings.Contains(all, "[redacted]") {
		t.Errorf("a file holds the redaction:\n%s", all)
	}
}
