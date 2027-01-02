package cli_test

import (
	"slices"
	"strings"
	"testing"
)

func TestGroupHelp(t *testing.T) {
	s := newSandbox(t)
	for _, c := range []struct {
		args          []string
		shows, hidden []string
	}{
		{[]string{"help"}, []string{"Look up:", "Tasks:", "Skills, agents and plugins:", "cstl role ", "cstl status ", "Setup and repair:", "cstl help files"},
			[]string{"role attach", "status rename"}},
		{[]string{"role"}, []string{"cstl roles", "cstl role add", "cstl role attach"}, []string{"cstl status", "cstl apps"}},
		{[]string{"help", "status"}, []string{"cstl statuses", "cstl status add", "cstl status remove"}, []string{"cstl role", "cstl task "}},
		{[]string{"graph"}, []string{"cstl graph index", "cstl graph status", "cstl graph show"}, []string{"cstl apps"}},
	} {
		out := s.ok(c.args...)
		for _, want := range c.shows {
			if !strings.Contains(out, want) {
				t.Errorf("%v does not show %q:\n%s", c.args, want, out)
			}
		}
		for _, unwanted := range c.hidden {
			if strings.Contains(out, unwanted) {
				t.Errorf("%v shows %q:\n%s", c.args, unwanted, out)
			}
		}
	}
	s.fails(`unknown command "role nonsense"`, "role", "nonsense")
}

// The examples `help files` prints are a context repo that passes `check` and answers.
func TestHelpFilesExampleIsAValidContext(t *testing.T) {
	s := newSandbox(t)
	var file string
	var files []string
	text := map[string]string{}
	for line := range strings.Lines(s.ok("help", "files")) {
		if name := strings.TrimSpace(line); line[0] != ' ' && (strings.HasSuffix(name, ".md") || strings.HasSuffix(name, ".yml")) {
			file, files = name, append(files, name)
		} else if rest, indented := strings.CutPrefix(line, "    "); indented && file != "" {
			text[file] += rest
		} else if strings.TrimSpace(line) != "" {
			file = ""
		}
	}
	if !slices.Contains(files, "workspace.yml") || !slices.Contains(files, "apps/orders.md") {
		t.Fatalf("files = %v", files)
	}
	for name, content := range text {
		s.write("new/"+name, content)
	}
	s.context = s.abs("new")
	if out := s.ok("check"); !strings.Contains(out, `"problems":[]`) {
		t.Errorf("check = %s", out)
	}
	assertContains(t, s.ok("how", "orders", "logs"), `"read_only_commands"`, `"connector_info"`)
	assertContains(t, s.ok("how", "orders", "payments"), `"found_in":"context"`)
}

func TestInitSaysWhatIsNext(t *testing.T) {
	s := newSandbox(t)
	answer := decode[struct{ Next []string }](s, "init", s.abs("new"))
	if !slices.Contains(answer.Next, "cstl help files") || !slices.Contains(answer.Next, "cstl check") {
		t.Errorf("next = %v", answer.Next)
	}
}
