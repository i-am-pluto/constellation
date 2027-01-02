package graph_test

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
	"constellation/internal/store/codegraph"
)

// oneStale asserts that the graph answers as stale for exactly this repo.
func oneStale(t *testing.T, coverage model.Coverage, key string) {
	t.Helper()
	want(t, coverage.Graph, "stale")
	want(t, coverage.StaleRepos, []string{key})
}

// none is a tool that succeeds but finds no calls between the repos.
func none(t *testing.T, run codegraph.Exec) codegraph.Exec {
	return func(args []string) (string, error) {
		if args[1] == "query_graph" && !strings.HasSuffix(flag(args, "--project"), "-billing") {
			return recording(t, "query-orders.json"), nil
		}
		return run(args)
	}
}

func TestOneRepoFailingSavesTheOthers(t *testing.T) {
	root, x := shop(t)
	if err := os.Mkdir(filepath.Join(root, "billing"), 0o755); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(x.ContextDir, "workspace.yml"),
		"repos:\n  billing: { path: ../billing }\n  orders: { path: ../orders }\n  web-checkout: { path: ../web-checkout }\n")
	refresh(t, x)
	r := newReplay(t, x, "billing")
	result := indexGraph(t, x, r.exec)
	if len(result.Failed) != 1 || result.Failed[0].Repo != "billing" {
		t.Errorf("failed = %+v", result.Failed)
	}
	want(t, result.Links, 1)
	want(t, incoming(t, x), []string{"web-checkout calls code web-checkout/app.py:4"})
	oneStale(t, coverage(t, x), "billing")
	want(t, indexGraph(t, x, r.exec).Links, 1)
	// A stored link no failed repo has a part in goes when it is no longer found.
	want(t, indexGraph(t, x, none(t, r.exec)).Links, 0)
	for _, args := range r.calls {
		if flag(args, "--mode") == "cross-repo-intelligence" && strings.Contains(strings.Join(args, " "), "-billing") {
			t.Errorf("a failed repo is a link target: %q", args)
		}
	}
}

func TestOneRepoFailingKeepsThePreviousLinks(t *testing.T) {
	for _, broken := range []string{"orders", "web-checkout"} {
		t.Run(broken, func(t *testing.T) {
			_, x := indexed(t)
			result := indexGraph(t, x, newReplay(t, x, broken).exec)
			if len(result.Indexed) != 1 || len(result.Failed) != 1 || result.Failed[0].Repo != broken {
				t.Errorf("result = %+v", result)
			}
			want(t, result.Links, 1)
			want(t, incoming(t, x), []string{"web-checkout calls code web-checkout/app.py:4"})
			oneStale(t, coverage(t, x), broken)
		})
	}
}

// A repo holding several apps, none owning the file, stands in for the app in a link.
func TestLinkToARepoKeyIsKeptWhenThatRepoFails(t *testing.T) {
	_, x := shop(t)
	apps := filepath.Join(x.ContextDir, "apps")
	if err := os.Remove(filepath.Join(apps, "orders.md")); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"orders-admin", "orders-api"} {
		write(t, filepath.Join(apps, name+".md"), "---\nname: "+name+"\nrepo: orders\n---\n")
	}
	refresh(t, x)
	want(t, indexGraph(t, x, newReplay(t, x, "").exec).Links, 1)
	want(t, indexGraph(t, x, newReplay(t, x, "orders").exec).Links, 1)
}

func TestFailedFirstRunSavesHealthyRepos(t *testing.T) {
	_, x := shop(t)
	want(t, indexGraph(t, x, newReplay(t, x, "orders").exec).Links, 0)
	oneStale(t, coverage(t, x), "orders")
}

func TestLinkIsKeptWhenOnlyItsEvidenceRepoFails(t *testing.T) {
	_, x := indexed(t)
	// The caller has moved, so neither end of the stored link is in the repo that fails.
	write(t, filepath.Join(x.ContextDir, "apps/web-checkout.md"), "---\nname: web-checkout\nrepo: orders\n---\n")
	refresh(t, x)
	want(t, indexGraph(t, x, newReplay(t, x, "web-checkout").exec).Links, 1)
}

func TestMovedAppLinkIsStoredOnceWhileItsOldRepoFails(t *testing.T) {
	root, x := indexed(t)
	if err := os.Mkdir(filepath.Join(root, "ui"), 0o755); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(x.ContextDir, "workspace.yml"),
		"repos:\n  orders: { path: ../orders }\n  ui: { path: ../ui }\n  web-checkout: { path: ../web-checkout }\n")
	write(t, filepath.Join(x.ContextDir, "apps/web-checkout.md"), "---\nname: web-checkout\nrepo: ui\n---\n")
	refresh(t, x)
	healthy, broken := newReplay(t, x, ""), newReplay(t, x, "web-checkout")
	// ui answers what web-checkout did before the move.
	result := indexGraph(t, x, func(args []string) (string, error) {
		for _, name := range []string{"--project", "--name"} {
			project := flag(args, name)
			if old, moved := strings.CutSuffix(project, "-ui"); moved {
				args = slices.Clone(args)
				args[slices.Index(args, project)] = old + "-web-checkout"
				out, err := healthy.exec(args)
				return strings.ReplaceAll(out, old+"-web-checkout", project), err
			}
		}
		return broken.exec(args)
	})
	want(t, result.Links, 1)
	want(t, incoming(t, x), []string{"web-checkout calls code ui/app.py:4"})
}
