package cli_test

import (
	"strings"
	"testing"
)

func TestDotIsCurrentAppForTasks(t *testing.T) {
	s := hubSandbox(t)
	for _, args := range [][]string{{"task", "add", "x", "--app", "."}, {"tasks", "--app", "."}} {
		out := s.runIn(s.abs("hub/web"), args...)
		if out.code != 0 || !strings.Contains(out.stdout, `"apps":["hub"]`) {
			t.Errorf("%v: exit %d: %s%s", args, out.code, out.stdout, out.stderr)
		}
	}
}

func TestTaskForABrokenAppSaysTheFileIsInvalid(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/orders.md", "---\nname: orders\nlinks: [\n---\n")
	out := s.run("task", "add", "x", "--app", "orders")
	if out.code != 1 || !strings.Contains(out.stderr, `"code":"invalid_file"`) || !strings.Contains(out.stderr, "orders.md") {
		t.Errorf("exit %d: %s%s", out.code, out.stdout, out.stderr)
	}
}

func TestClaimNeedsAnOpenSecondColumn(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "statuses: [backlog, { name: shipped, closed: true }]\n")
	s.ok("task", "add", "x")
	out := s.run("task", "claim", "T-1", "--as", "a")
	if out.code != 4 || !strings.Contains(out.stderr, "open second column") {
		t.Errorf("exit %d: %s%s", out.code, out.stdout, out.stderr)
	}
	s.assertTasks([]string{"T-1"})
}

func TestCheckReportsSecretsInItemsAndNumbers(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "connections:\n  - { role: logs, connector: u, info: { password: 90210123 } }\n"))
	s.write("ctx/skills/s/SKILL.md", "---\ndescription: [\n---\npassword=hunter2\n")
	s.write("ctx/agents/a.md", "---\nname: a\ndescription: d\n---\ntoken: hunter2\n")
	s.write("ctx/plugins/p/plugin.yml", "source: a@b\napi_key: hunter2\n")
	s.checkReports(`info\.password: `, `skills/s/SKILL\.md`, `agents/a\.md`, `plugins/p/plugin\.yml`)
	if out := s.run("check").stdout; strings.Contains(out, "hunter2") || strings.Contains(out, "90210123") {
		t.Errorf("check shows a secret: %s", out)
	}
}

func TestCheckReportsAnUnlistedLinkedSkill(t *testing.T) {
	s := newSandbox(t)
	s.write("outside/SKILL.md", "x")
	s.mkdir("ctx/skills/inner")
	s.symlink("outside", "ctx/skills/whole")
	s.symlink("outside/SKILL.md", "ctx/skills/inner/SKILL.md")
	s.checkReports(`"file":"skills/whole","message":"is a link`, `"file":"skills/inner","message":"is a link`)
}

func TestMissingContextIsUnavailable(t *testing.T) {
	s := newSandbox(t)
	for _, args := range [][]string{{"apps"}, {"check"}, {"skills"}, {"agents"}, {"plugins"}, {"install", "skill", "x"}} {
		out := s.run(append(args, "--context", s.abs("gone"))...)
		if out.code != 5 || !strings.Contains(out.stderr, `"code":"unavailable"`) {
			t.Errorf("%v: exit %d: %s%s", args, out.code, out.stdout, out.stderr)
		}
	}
}
