package cli_test

import (
	"os"
	"strings"
	"testing"
)

func TestLinkedItemDirectoriesAreNotListed(t *testing.T) {
	for dir, outside := range map[string]string{
		"skills":  "outside/leaked-name/SKILL.md",
		"agents":  "outside/leaked-name.md",
		"plugins": "outside/leaked-name/plugin.yml",
	} {
		s := newSandbox(t)
		s.write(outside, "x")
		if err := os.RemoveAll(s.abs("ctx/" + dir)); err != nil {
			t.Fatal(err)
		}
		s.symlink("outside", "ctx/"+dir)
		out := s.run(dir)
		if out.code != 1 || strings.Contains(out.stdout+out.stderr, "leaked-name") || !strings.Contains(out.stderr, "is a link") {
			t.Errorf("%s: exit %d %s%s", dir, out.code, out.stdout, out.stderr)
		}
		s.checkReports(`"file":"` + dir + `","message":"is a link`)
	}
}
