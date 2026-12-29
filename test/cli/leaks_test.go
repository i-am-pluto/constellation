package cli_test

import (
	"strings"
	"testing"
)

func TestCommandsAndLinkSkillsShowNoSecret(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/hub2.md", "---\nname: hub2\n---\n")
	s.write("ctx/apps/hub.md", "---\nname: hub\n"+
		"links:\n  - { to: hub2, read: [\"GET /a?api_key=LEAK1\"], skills: [{ do: q, skill: s, when: \"password=LEAK2\" }] }\n"+
		"connections:\n  - { role: logs, use: db, read: [\"curl -H 'Authorization: Bearer LEAKtoken3' http://h\", \"psql postgres://u:LEAK4@h/db\"] }\n---\n")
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
	s.write("ctx/apps/hub.md", "---\nname: hub\ndescription: zebra\nconnections:\n  - { role: logs, use: db, info: { api_key: [LEAKLIST] } }\n---\n")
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
