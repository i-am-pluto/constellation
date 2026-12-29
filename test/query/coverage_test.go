package query_test

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"constellation/internal/model"
)

func TestCoverageFollowsDetachedHeadsAndLinkedWorktrees(t *testing.T) {
	x := setup(t, nil)
	root := filepath.Dir(x.ContextDir)
	write := func(name, text string) {
		t.Helper()
		file := filepath.Join(root, name)
		if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
			t.Fatal(err)
		}
		files{name: text}.writeTo(t, root)
	}
	// orders is detached; payments is a linked worktree, whose branch lives in the main git directory.
	write("orders/.git/HEAD", "aaaa\n")
	write("main/.git/worktrees/payments/HEAD", "ref: refs/heads/wt\n")
	write("main/.git/worktrees/payments/commondir", "../..\n")
	write("main/.git/refs/heads/wt", "cccc\n")
	write("payments/.git", "gitdir: ../main/.git/worktrees/payments\n")
	heads := map[string]string{"orders": "aaaa", "payments": "cccc", "web-checkout": ""}
	if err := x.SaveGraphLinks(nil, indexedAt, heads); err != nil {
		t.Fatal(err)
	}
	coverage := func() model.Coverage { return *links(t, x, "orders", "in").Coverage }
	want(t, coverage().Graph, "fresh")

	write("orders/.git/HEAD", "bbbb\n")
	write("main/.git/refs/heads/wt", "dddd\n")
	want(t, coverage().StaleRepos, []string{"orders", "payments"})
}

func TestCoverageIsStaleForARepoAddedAfterIndexing(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x)
	files{"workspace.yml": "repos:\n  orders: { path: ../orders }\n  added: { path: ../added }\n"}.writeTo(t, x.ContextDir)
	refresh(t, x)
	want(t, links(t, x, "orders", "in").Coverage.StaleRepos, []string{"added"})
}

func TestSearchIsTruncatedOnlyPastTwentyHits(t *testing.T) {
	x := setup(t, nil)
	add := func(i int) {
		files{"decisions/d" + strconv.Itoa(i) + ".md": "quagga\n"}.writeTo(t, x.ContextDir)
	}
	if err := os.MkdirAll(filepath.Join(x.ContextDir, "decisions"), 0o755); err != nil {
		t.Fatal(err)
	}
	for i := range 20 {
		add(i)
	}
	refresh(t, x)
	// "qu" is too short for the trigram index, so it takes the other query.
	for _, query := range []string{"quagga", "qu"} {
		got := search(t, x, query)
		want(t, []any{len(got.Hits), got.Truncated}, []any{20, false})
	}
	add(20)
	refresh(t, x)
	for _, query := range []string{"quagga", "qu"} {
		got := search(t, x, query)
		want(t, []any{len(got.Hits), got.Truncated}, []any{20, true})
	}
}

func TestSearchPicksUpAnEditedSkill(t *testing.T) {
	x := setup(t, nil)
	if hasHit(search(t, x, "quagga"), "opensearch-errors") {
		t.Fatal("hit before the edit")
	}
	files{"+skills/opensearch-errors/SKILL.md": "\nquagga\n"}.writeTo(t, x.ContextDir)
	refresh(t, x)
	if !hasHit(search(t, x, "quagga"), "opensearch-errors") {
		t.Error("an edited skill is not reindexed")
	}
}

func TestCoverageIsNotFreshWhenTheWorkspaceCannotBeRead(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x)
	files{"workspace.yml": "repos: [\n"}.writeTo(t, x.ContextDir)
	refresh(t, x)
	answer := links(t, x, "orders", "in")
	want(t, answer.Coverage.Graph, "stale")
	if !strings.Contains(strings.Join(answer.Warnings, ";"), "workspace.yml cannot be read") {
		t.Errorf("warnings = %v", answer.Warnings)
	}
}
