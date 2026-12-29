package cli_test

import (
	"strings"
	"testing"
)

// What was typed is quoted back by errors and misses; a secret in it must not be.
func TestFailuresAndMissesShowNoSecret(t *testing.T) {
	s := newSandbox(t)
	const typed = "password=LEAK"
	for _, args := range [][]string{
		{typed}, {"task", "move", typed, "done"}, {"install", "skill", typed}, {"role", "remove", typed},
		{"app", typed}, {"how", "orders", typed}, {"task", typed}, {"tasks", "--app", typed},
	} {
		if out := s.run(args...); strings.Contains(out.stdout+out.stderr, "LEAK") {
			t.Errorf("%q shows the secret: %s%s", args, out.stdout, out.stderr)
		}
	}
}

func TestUnknownShortOptionIsAUsageError(t *testing.T) {
	s := newSandbox(t)
	s.fails(`unknown option '-x'`, "apps", "-x")
	if out := s.run("apps", "-x"); out.code != 2 || !strings.Contains(out.stderr, `"code":"usage"`) {
		t.Errorf("exit %d: %s", out.code, out.stderr)
	}
}

// `task` is both a command and a group: the group's help has to explain the command too.
func TestTaskGroupHelpExplainsTask(t *testing.T) {
	s := newSandbox(t)
	assertContains(t, s.ok("help", "task"), "cstl task <id>", "cstl task claim")
}
