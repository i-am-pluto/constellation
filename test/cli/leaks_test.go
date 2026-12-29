package cli_test

import (
	"strings"
	"testing"
)

func TestCommandsAndLinkSkillsShowNoSecret(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/hub2.md", "---\nname: hub2\n---\n")
	s.write("ctx/apps/hub.md", "---\nname: hub\n"+
		"links:\n  - { to: hub2, read_only_commands: [\"GET /a?api_key=LEAK1\"], skills: [{ do: q, skill: s, when: \"password=LEAK2\" }] }\n"+
		"connections:\n  - { role: logs, connector: db, read_only_commands: [\"curl -H 'Authorization: Bearer LEAKtoken3' http://h\", \"psql postgres://u:LEAK4@h/db\"] }\n---\n")
	for _, args := range [][]string{
		{"app", "hub"}, {"links", "hub"}, {"links", "hub2"}, {"how", "hub", "logs"}, {"how", "hub", "hub2"},
	} {
		if out := s.ok(args...); strings.Contains(out, "LEAK") {
			t.Errorf("%v shows a secret: %s", args, out)
		}
	}
}

// `app` redacts every string under a secret key; search shows the same values from its own text.
func TestSearchShowsNoListedSecret(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/hub.md", "---\nname: hub\ndescription: zebra\nconnections:\n  - { role: logs, connector: db, info: { api_key: [LEAKLIST] } }\n---\n")
	for _, args := range [][]string{{"app", "hub"}, {"search", "zebra"}} {
		if out := s.ok(args...); strings.Contains(out, "LEAK") {
			t.Errorf("%v shows the secret: %s", args, out)
		}
	}
}

// A claim left in a task of the first column (edited by hand, or its column was moved first) is
// not shown there, and must not come back when the task moves on.
func TestMoveOutOfTheFirstColumnDropsAnOldClaim(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/tasks/T-1.md", "---\ntitle: x\nstatus: todo\nclaimed_by: ghost\n---\n")
	moved := s.task("move", "T-1", "review")
	if after := s.task("T-1"); moved.ClaimedBy != "" || after.ClaimedBy != "" {
		t.Errorf("claimed_by: move answered %q, then task answers %q", moved.ClaimedBy, after.ClaimedBy)
	}
}

// Removing the first column moves its tasks on: a claim left in one of them does not come along.
func TestRemovingTheFirstColumnDropsAnOldClaim(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/tasks/T-1.md", "---\ntitle: x\nstatus: todo\nclaimed_by: ghost\n---\n")
	s.ok("status", "remove", "todo", "--to", "review")
	if after := s.task("T-1"); after.ClaimedBy != "" {
		t.Errorf("claimed_by = %q", after.ClaimedBy)
	}
}

// The redaction of a whole answer takes numbers and maps under a secret key, and leaves a repo's
// directory alone whatever the repo is called.
func TestSecretKeysCoverMapsAndNumbersButNotRepoNames(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "repos:\n  token-service: { path: code/ts }\n")
	s.write("ctx/apps/hub.md", "---\nname: hub\nrepo: token-service\nconnections:\n"+
		"  - { role: logs, connector: db, info: { credentials: { pin: 90210, deep: [LEAK] }, token_env: KEPT } }\n---\n")
	out := s.ok("app", "hub")
	if strings.Contains(out, "90210") || strings.Contains(out, "LEAK") {
		t.Errorf("shows a secret: %s", out)
	}
	assertContains(t, out, `"token_env":"KEPT"`, `"token-service":"`+s.abs("ctx/code/ts")+`"`)
	if check := s.run("check").stdout; strings.Contains(check, `"file":"workspace.yml"`) {
		t.Errorf("check = %s", check)
	}
}
