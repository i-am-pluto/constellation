package cli_test

import (
	"slices"
	"strings"
	"testing"
)

// citing is a sandbox whose app `x` is in the repo `orders`, which is on this machine and holds `files`.
func citing(t *testing.T, frontmatter string, files map[string]string) *sandbox {
	t.Helper()
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "repos:\n  orders: { path: ../orders }\n  away: { path: ../nowhere }\n")
	s.mkdir("orders")
	for name, text := range files {
		s.write("orders/"+name, text)
	}
	// `path` keeps it apart from the app `orders`.
	s.write("ctx/apps/x.md", app("x", "repo: orders\npath: x\n"+frontmatter))
	return s
}

// facts is an app's `facts`, one for each evidence written as the inside of a map.
func facts(evidence ...string) string {
	out := "facts:\n"
	for _, e := range evidence {
		out += "  - { fact: f, evidence: [{ " + e + " }] }\n"
	}
	return out
}

// passes expects `check` to report nothing about the app `x`.
func (s *sandbox) passes() {
	s.t.Helper()
	if out := s.run("check").stdout; strings.Contains(out, "apps/x.md") {
		s.t.Errorf("check = %s", out)
	}
}

func TestCheckedIsReturnedAndMustBeADate(t *testing.T) {
	s := citing(t, "links:\n  - { to: orders, checked: 2027-01-01 }\n"+
		"connections:\n  - { role: logs, connector: u, checked: \"2027-01-02\" }\n"+
		"facts:\n  - { fact: f, checked: 2027-01-03 }\n", nil)
	assertContains(t, s.ok("app", "x"), `"checked":"2027-01-01"`, `"checked":"2027-01-02"`, `"checked":"2027-01-03"`)
	assertContains(t, s.ok("how", "x", "logs"), `"checked":"2027-01-02"`)
	assertContains(t, s.ok("how", "x", "orders"), `"checked":"2027-01-01"`)
	assertContains(t, s.ok("links", "x"), `"checked":"2027-01-01"`)
	s.passes()

	for _, bad := range []string{"yesterday", "2027-02-30", "2027-01-01T10:00:00Z", "2027"} {
		s.write("ctx/apps/x.md", app("x", "connections:\n  - { role: logs, connector: u, checked: "+bad+" }\n"))
		s.checkReports(`apps/x.md","message":"connections\[0\]\.checked: must `)
	}
}

func TestCheckReportsMovedEvidenceWithItsNewLine(t *testing.T) {
	s := citing(t, "links:\n  - { to: orders, evidence: [{ repo: orders, path: src/app.py, line: 1, text: /v1/charges }] }\n"+
		"connections:\n  - { role: logs, connector: u, evidence: [{ repo: orders, path: src/app.py, line: 99, text: /v1/charges }] }\n"+
		facts("repo: orders, path: src/app.py, line: 0, text: /v1/charges", "repo: orders, path: src/app.py, line: 2, text: /v1/refunds"),
		map[string]string{"src/app.py": "import http\n\nhttp.post('/v1/charges')\n"})
	s.checkReports(
		`"code":"stale_evidence","file":"apps/x.md","message":"links\[0\]\.evidence\[0\]: [^"]*moved to line 3"`,
		`"connections\[0\]\.evidence\[0\]: [^"]*moved to line 3"`,
		`"facts\[0\]\.evidence\[0\]: [^"]*moved to line 3"`,
		`"code":"stale_evidence","file":"apps/x.md","message":"facts\[1\]\.evidence\[0\]: `)
	if out := s.run("check").stdout; strings.Contains(out, "http.post") || strings.Contains(out, "import") {
		t.Errorf("check quotes the file: %s", out)
	}
}

func TestCheckPassesEvidenceThatStillHolds(t *testing.T) {
	citing(t, facts(
		"repo: orders, path: crlf.py, line: 2, text: post()",
		"repo: orders, path: crlf.py, line: 2",
		"repo: orders, path: crlf.py, text: post()",
		"repo: orders, path: crlf.py",
		"repo: orders, path: crlf.py, line: 2, text: \"post()\\r\\n\"",
		"repo: orders, path: last.py, line: 2, text: end",
	), map[string]string{"crlf.py": "a\r\npost()\r\n", "last.py": "a\nend"}).passes()
}

func TestCheckReportsMissingFileAndShortFile(t *testing.T) {
	s := citing(t, facts(
		"repo: orders, path: gone.py, line: 1",
		"repo: orders, path: two.py, line: 3",
		"repo: orders, path: two.py, line: 0",
		"repo: orders, path: two.py, text: absent",
		"repo: orders, path: dir",
		"repo: orders, path: two.py/below",
		"repo: orders, path: big.py, line: 9",
	), map[string]string{"two.py": "a\nb\n", "dir/f": "", "big.py": strings.Repeat("a", 2<<20+1)})
	s.checkReports(
		`"code":"missing_evidence","file":"apps/x.md","message":"facts\[0\]\.`,
		`"code":"stale_evidence","file":"apps/x.md","message":"facts\[1\]\.`,
		`"code":"stale_evidence","file":"apps/x.md","message":"facts\[2\]\.`,
		`"code":"stale_evidence","file":"apps/x.md","message":"facts\[3\]\.`,
		`"code":"missing_evidence","file":"apps/x.md","message":"facts\[4\]\.`,
		`"code":"missing_evidence","file":"apps/x.md","message":"facts\[5\]\.`)
	if out := s.run("check").stdout; strings.Contains(out, "facts[6]") {
		t.Errorf("a file over 2 MiB is read: %s", out)
	}
}

func TestCheckSkipsReposNotOnThisMachine(t *testing.T) {
	s := citing(t, facts(
		"repo: away, path: gone.py, line: 1, text: x",
		"repo: unlisted, path: ../gone.py",
	), nil)
	s.passes()
	s.write("ctx/apps/x.md", app("x", "repo: away\ndocs:\n  - { title: t, path: gone.md }\n"))
	s.passes()
}

func TestEvidenceCannotEscapeTheRepo(t *testing.T) {
	s := citing(t, "", map[string]string{"in.py": ""})
	s.write("secret/key.py", "TOPSECRET\n")
	s.symlink("secret/key.py", "orders/file.py")
	s.symlink("secret", "orders/dir")
	paths := []string{"../secret/key.py", s.abs("secret/key.py"), "file.py", "dir/key.py"}
	var cited, wants []string
	for i, path := range paths {
		cited = append(cited, "repo: orders, path: \""+path+"\", line: 2, text: TOP")
		wants = append(wants, `"code":"missing_evidence","file":"apps/x.md","message":"facts\[`+string(rune('0'+i))+`\]\.`)
	}
	s.write("ctx/apps/x.md", app("x", "repo: orders\n"+facts(cited...)))
	s.checkReports(wants...)
	if out := s.run("check").stdout; strings.Contains(out, "TOPSECRET") || strings.Contains(out, "moved to") {
		t.Errorf("check read outside the repo: %s", out)
	}
}

func TestCheckReportsMissingDocs(t *testing.T) {
	s := citing(t, "docs:\n  - { title: a, path: docs/a.md }\n  - { title: b, path: docs }\n  - { title: c, path: gone.md }\n"+
		"  - { title: d, path: ../secret.md }\n  - { title: e, path: /etc/hostname }\n  - { title: f, path: link.md }\n",
		map[string]string{"docs/a.md": ""})
	s.write("secret.md", "")
	s.symlink("secret.md", "orders/link.md")
	s.write("ctx/apps/y.md", app("y", "docs:\n  - { title: a, path: /etc/hostname }\n  - { title: b, path: any.md }\n"))
	s.checkReports(
		`"code":"missing_doc","file":"apps/x.md","message":"docs\[2\]\.path: `,
		`"code":"missing_doc","file":"apps/x.md","message":"docs\[3\]\.path: `,
		`"code":"missing_doc","file":"apps/x.md","message":"docs\[4\]\.path: `,
		`"code":"missing_doc","file":"apps/x.md","message":"docs\[5\]\.path: `,
		`"code":"missing_doc","file":"apps/y.md","message":"docs\[0\]\.path: `)
	if out := s.run("check").stdout; strings.Count(out, "missing_doc") != 5 {
		t.Errorf("check = %s", out)
	}
}

func TestAppListsUncheckedRoles(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "connections:\n"+
		"  - { role: logs, connector: u, read_only_commands: [a], checked: 2027-01-01 }\n"+
		"  - { role: logs, connector: v, read_only_commands: [b] }\n"+
		"  - { role: metrics, connector: u, read_only_commands: [a], checked: 2027-01-01 }\n"+
		"  - { role: alerts, connector: u }\n"+
		"  - { role: database, connector: u, read_only_commands: [a] }\n"+
		"  - { role: traces, connector: u, read_only_commands: [a] }\n"))
	type answer struct {
		App struct{ Unchecked []string }
	}
	// `traces` is not expected.
	if got := decode[answer](s, "app", "x").App.Unchecked; !slices.Equal(got, []string{"logs", "database"}) {
		t.Errorf("unchecked = %v, want logs and database", got)
	}
}
