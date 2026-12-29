package cli_test

import (
	"slices"
	"strings"
	"testing"
)

const billingApp = `---
name: billing
team_field: kept # and this comment
connections:
  # where to look first
  - role: logs
    connector: opensearch
    extra: kept too
  - { role: database, connector: postgres }
---
# Billing

role: logs
`

type skill struct {
	Do, Skill, When, Path string
	ListedOn              string `json:"listed_on"`
}

type role struct {
	Name, Description string
	UsedBy            []string `json:"used_by"`
	Skills            []skill
}

// role is the named role as `roles` lists it, nil when it does not.
func (s *sandbox) role(name string) *role {
	s.t.Helper()
	for _, r := range decode[struct{ Roles []role }](s, "roles").Roles {
		if r.Name == name {
			return &r
		}
	}
	return nil
}

func (s *sandbox) assertUsedBy(name string, apps ...string) {
	s.t.Helper()
	if r := s.role(name); r == nil || !slices.Equal(r.UsedBy, apps) {
		s.t.Errorf("role %s = %+v, want used by %v", name, r, apps)
	}
}

// onlyUnknownKeys expects `check` to report nothing but billing's own keys, which rewrites must keep.
func (s *sandbox) onlyUnknownKeys() {
	s.t.Helper()
	out := s.run("check").stdout
	if strings.Count(out, `"file":`) != 2 || strings.Count(out, `"code":"unknown_key","file":"apps/billing.md"`) != 2 {
		s.t.Errorf("check = %s", out)
	}
}

func billingSandbox(t *testing.T) *sandbox {
	s := newSandbox(t)
	s.write("ctx/apps/billing.md", billingApp)
	return s
}

func TestRoleIsAddedAndRenamedAndAppFilesFollow(t *testing.T) {
	s := billingSandbox(t)
	s.assertUsedBy("logs", "billing", "orders")
	s.onlyUnknownKeys()
	s.ok("role", "add", "feature-flags", "--description", "where flags are flipped")
	if r := s.role("feature-flags"); r == nil || r.Description != "where flags are flipped" {
		t.Errorf("feature-flags = %+v", r)
	}
	moved := s.moved("role", "rename", "logs", "logging")
	if !slices.Equal(moved, []string{"billing", "orders"}) {
		t.Errorf("moved %v", moved)
	}
	s.assertUsedBy("logging", "billing", "orders")
	want := strings.Replace(billingApp, "- role: logs", "- role: logging", 1)
	if got := s.read("ctx/apps/billing.md"); got != want {
		t.Errorf("only the role should change, got:\n%s", got)
	}
	assertContains(t, s.ok("app", "billing"), `"role":"logging"`)
}

func TestRoleInUseIsRemovedOnlyWithAReplacement(t *testing.T) {
	s := billingSandbox(t)
	s.fails("used by billing, orders; add --to", "role", "remove", "logs")
	s.ok("role", "remove", "logs", "--to", "metrics")
	if r := s.role("logs"); r != nil {
		t.Errorf("removed role is still listed: %+v", r)
	}
	s.assertUsedBy("metrics", "billing", "orders")
	s.ok("role", "remove", "cost")
	s.onlyUnknownKeys()
}

func TestRoleNobodyDefinedIsReported(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/billing.md", strings.Replace(billingApp, "- role: logs", "- role: log", 1))
	s.checkReports(`apps/billing\.md.*connections\[0\]\.role: not a role`)
	app := decode[struct {
		App struct{ Connections []map[string]any }
	}](s, "app", "billing").App
	if len(app.Connections) != 2 {
		t.Errorf("the app should still load, connections = %v", app.Connections)
	}
	s.ok("role", "add", "log")
	s.onlyUnknownKeys()
}

func TestBadRoleInputChangesNothing(t *testing.T) {
	s := newSandbox(t)
	before := s.read("ctx/workspace.yml")
	s.failsAll([]mistake{
		{"must match", []string{"role", "add", "Bad Name"}},
		{"already exists", []string{"role", "add", "logs"}},
		{"already exists", []string{"role", "rename", "logs", "database"}},
		{`no role "nope"`, []string{"role", "remove", "nope"}},
		{`no role "logs"`, []string{"role", "remove", "logs", "--to", "logs"}},
		{"needs --description", []string{"role", "edit", "logs"}},
	})
	if after := s.read("ctx/workspace.yml"); after != before {
		t.Errorf("workspace changed:\n%s", after)
	}
}

// attachedSandbox has the trace-checkout skill on the logs role, attached twice.
func attachedSandbox(t *testing.T) (*sandbox, skill) {
	s := billingSandbox(t)
	s.ok("role", "attach", "logs", "trace-checkout", "--do", "query", "--when", "searching logs")
	s.ok("role", "attach", "logs", "trace-checkout", "--do", "query", "--when", "reading logs")
	return s, skill{Do: "query", Skill: "trace-checkout", When: "reading logs",
		Path: s.abs("ctx/skills/trace-checkout/SKILL.md")}
}

func TestRoleCarriesSkillsThatHowAndRolesPointTo(t *testing.T) {
	s, want := attachedSandbox(t)
	if r := s.role("logs"); r == nil || !slices.Equal(r.Skills, []skill{want}) {
		t.Errorf("logs = %+v, want skills %+v", r, want)
	}
	s.ok("role", "edit", "logs", "--description", "log search")
	s.ok("role", "rename", "logs", "logging")
	matches := decode[struct {
		Connections []struct {
			RoleDescription string `json:"role_description"`
			Skills          []skill
		}
	}](s, "how", "billing", "logging").Connections
	want.ListedOn = "role"
	if len(matches) == 0 || matches[0].RoleDescription != "log search" || !slices.Equal(matches[0].Skills, []skill{want}) {
		t.Errorf("matches = %+v, want skills %+v", matches, want)
	}
}

func TestBadAttachChangesNothingAndDetachRemovesTheSkill(t *testing.T) {
	s, _ := attachedSandbox(t)
	before := s.read("ctx/workspace.yml")
	s.failsAll([]mistake{
		{`no skill "nope"`, []string{"role", "attach", "logs", "nope", "--do", "query", "--when", "x"}},
		{"no skill", []string{"role", "attach", "logs", "../../x", "--do", "query", "--when", "x"}},
		{"needs --do", []string{"role", "attach", "logs", "trace-checkout"}},
		{"has no skill", []string{"role", "detach", "logs", "nope"}},
	})
	if after := s.read("ctx/workspace.yml"); after != before {
		t.Errorf("workspace changed:\n%s", after)
	}
	s.ok("role", "detach", "logs", "trace-checkout")
	if r := s.role("logs"); r == nil || len(r.Skills) != 0 {
		t.Errorf("logs = %+v, want no skills", r)
	}
}

func TestCheckReportsARoleSkillWithNoFile(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "roles: [{ name: logs, skills: [{ do: query, skill: gone, when: x }] }, database]\n")
	s.checkReports(`skill \\"gone\\" has no`)
}
