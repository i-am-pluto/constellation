package cli_test

import (
	"strings"
	"testing"
)

func TestCheckReportsContradictionAndUnknownNotApplicable(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "connections:\n  - { role: logs, connector: opensearch }\n"+
		"docs:\n  - { title: Guide, url: http://x }\nnot_applicable: { logs: none, docs: none, trace: none, cost: free }\n"))
	s.checkReports(`"code":"not_applicable_recorded","file":"apps/x.md","message":"not_applicable\.logs: `,
		`"message":"not_applicable\.docs: `, `apps/x.md","message":"not_applicable\.trace: not a role`)
	if out := s.run("check").stdout; strings.Contains(out, "not_applicable.cost") {
		t.Errorf("check = %s", out)
	}
	s.write("ctx/apps/x.md", app("x", "not_applicable: { logs: '' }\n"))
	s.checkReports(`not_applicable\.logs: must be a non-empty string`)
}

func TestConfigVarNamesAreNotRedacted(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "connections:\n  - role: config\n    connector: env\n"+
		"    info:\n      vars:\n        - { name: OPENFIT_TOKEN, for: x }\n"))
	assertContains(t, s.ok("how", "x", "config"), `{"for":"x","name":"OPENFIT_TOKEN"}`)
	if out := s.run("check").stdout; strings.Contains(out, "apps/x.md") {
		t.Errorf("check = %s", out)
	}
}
