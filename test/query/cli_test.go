package query_test

// The command line over the index and the code graph, run in process.

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"constellation/internal/cli"
)

type output struct {
	code           int
	stdout, stderr string
}

// run is one `cstl` command with its output captured.
func run(t *testing.T, args ...string) output {
	t.Helper()
	capture := func(stream **os.File) func() string {
		file, err := os.CreateTemp(t.TempDir(), "out")
		if err != nil {
			t.Fatal(err)
		}
		old := *stream
		*stream = file
		return func() string {
			*stream = old
			defer file.Close()
			text, err := os.ReadFile(file.Name())
			if err != nil {
				t.Fatal(err)
			}
			return string(text)
		}
	}
	stdout, stderr := capture(&os.Stdout), capture(&os.Stderr)
	code := cli.Main(args)
	return output{code, stdout(), stderr()}
}

func (o output) json(t *testing.T) (value struct {
	Found    *bool
	Version  *string
	Links    json.RawMessage
	Apps     json.RawMessage
	Hits     []struct{ Ref string }
	Failed   []any
	Problems json.RawMessage
}) {
	t.Helper()
	if err := json.Unmarshal([]byte(o.stdout), &value); err != nil {
		t.Fatalf("%v in %q (exit %d, stderr %q)", err, o.stdout, o.code, o.stderr)
	}
	return value
}

// sandbox copies a fixture into a temporary root and keeps every user path inside it.
func sandbox(t *testing.T, fixture string) string {
	t.Helper()
	root := t.TempDir()
	if err := os.CopyFS(root, os.DirFS(fixture)); err != nil {
		t.Fatal(err)
	}
	t.Setenv("HOME", root)
	for _, name := range []string{"XDG_CONFIG_HOME", "XDG_DATA_HOME", "CSTL_CONTEXT", "CSTL_CBM_BIN"} {
		t.Setenv(name, "")
	}
	t.Setenv("CSTL_DB", filepath.Join(root, "db/index.db"))
	t.Chdir(root)
	return root
}

func cliCallers(t *testing.T, context string) []string {
	t.Helper()
	var links []struct{ From string }
	answer := run(t, "links", "orders", "--direction", "in", "--context", context)
	if err := json.Unmarshal(answer.json(t).Links, &links); err != nil {
		t.Fatal(err)
	}
	from := []string{}
	for _, l := range links {
		from = append(from, l.From)
	}
	return from
}

func TestInitKeepsAnotherPointerUnlessForced(t *testing.T) {
	root := sandbox(t, t.TempDir())
	pointer := func() string {
		text, err := os.ReadFile(filepath.Join(root, ".config/cstl/config.json"))
		var config struct{ Context string }
		if err != nil || json.Unmarshal(text, &config) != nil {
			t.Fatalf("user config: %v %s", err, text)
		}
		return config.Context
	}
	if first, check := run(t, "init", "one"), run(t, "check"); first.code != 0 || check.code != 0 {
		t.Fatalf("init %+v, check %+v", first, check)
	}
	refused := run(t, "init", "two")
	if refused.code != 1 || !strings.Contains(refused.stderr, "--force") || pointer() != filepath.Join(root, "one") {
		t.Errorf("refused = %+v, pointer %s", refused, pointer())
	}
	if forced := run(t, "init", "two", "--force"); forced.code != 0 || pointer() != filepath.Join(root, "two") {
		t.Errorf("forced = %+v, pointer %s", forced, pointer())
	}
}

func TestCheckReportsProblems(t *testing.T) {
	root := sandbox(t, t.TempDir())
	run(t, "init", "ctx")
	if err := os.WriteFile(filepath.Join(root, "ctx/apps/bad.md"), []byte("no frontmatter\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	bad := run(t, "check")
	problems := string(bad.json(t).Problems)
	if bad.code != 1 || !regexp.MustCompile(`apps/bad\.md.*frontmatter`).MatchString(problems) {
		t.Errorf("exit %d, problems %s", bad.code, problems)
	}
}

func TestQuestionsPrintJSONFromAFreshIndex(t *testing.T) {
	context := filepath.Join(sandbox(t, "../../testdata"), "ctx")
	ask := func(args ...string) output { return run(t, append(args, "--context", context)...) }
	if got := cliCallers(t, context); len(got) != 1 || got[0] != "web-checkout" {
		t.Errorf("callers = %v", got)
	}
	if hits := ask("search", "card", "processor").json(t).Hits; len(hits) == 0 || hits[0].Ref != "payments" {
		t.Errorf("hits = %v", hits)
	}
	if found := ask("app", "ordres").json(t).Found; found == nil || *found {
		t.Errorf("found = %v, want false", found)
	}
	var apps []any
	if err := json.Unmarshal(ask("apps").json(t).Apps, &apps); err != nil || len(apps) != 3 {
		t.Errorf("apps = %v, %v", apps, err)
	}
	if count := string(ask("reindex").json(t).Apps); count != "3" {
		t.Errorf("reindexed apps = %s", count)
	}
	if bad := ask("links", "orders", "--direction", "sideways"); bad.code != 1 || !strings.Contains(bad.stderr, "in, out, both") {
		t.Errorf("bad direction = %+v", bad)
	}
}

func TestGraphStatusWorksWithoutABinary(t *testing.T) {
	context := filepath.Join(sandbox(t, "../../testdata/shop"), "ctx")
	t.Setenv("CSTL_CBM_BIN", filepath.Join(context, "absent"))
	status := run(t, "graph", "status", "--context", context)
	if answer := status.json(t); status.code != 0 || answer.Version != nil || string(answer.Links) != "0" {
		t.Errorf("status = %+v", status)
	}
	index := run(t, "graph", "index", "--context", context)
	if index.code != 1 || !strings.Contains(index.stderr, "CSTL_CBM_BIN") {
		t.Errorf("index = %+v", index)
	}
}

func TestGraphIndexWithABrokenBinaryFailsWithoutLeaking(t *testing.T) {
	root := sandbox(t, "../../testdata/shop")
	context := filepath.Join(root, "ctx")
	for name, body := range map[string]string{
		"crash":   `echo "token=hunter22abc" >&2; kill -SEGV $$`,
		"garbage": `echo "<html>token=hunter22abc"`,
	} {
		bin := filepath.Join(root, name)
		script := "#!/bin/sh\nif [ \"$1\" = --version ]; then echo \"codebase-memory-mcp 0.13.0\"; exit 0; fi\n" + body + "\n"
		if err := os.WriteFile(bin, []byte(script), 0o755); err != nil {
			t.Fatal(err)
		}
		t.Setenv("CSTL_CBM_BIN", bin)
		indexed := run(t, "graph", "index", "--context", context)
		if failed := indexed.json(t).Failed; indexed.code != 1 || len(failed) != 2 {
			t.Errorf("%s: %+v", name, indexed)
		}
		if strings.Contains(indexed.stdout+indexed.stderr, "hunter22") {
			t.Errorf("%s leaks the secret: %+v", name, indexed)
		}
	}
}
