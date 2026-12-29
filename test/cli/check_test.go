package cli_test

import (
	"strings"
	"testing"
)

func app(name, more string) string { return "---\nname: " + name + "\n" + more + "---\n" }

func TestCheckReports(t *testing.T) {
	for code, c := range map[string]struct {
		files map[string]string
		wants []string
	}{
		"unknown_key": {map[string]string{
			"apps/x.md":      app("x", "conections: []\nlinks: [{ to: orders, pth: 1 }]\nconnections:\n  - { role: logs, connector: opensearch, on: deployment:x, raed: [] }\n"),
			"+workspace.yml": "status: [a]\nconnectors:\n  opensearch: { anything: goes, app: orders, skills: [{ do: q, skill: opensearch-errors, when: w, wen: z }] }\n",
		}, []string{`apps/x.md","message":"conections: `, `links\[0\]\.pth: `, `connections\[0\]\.raed: `, `workspace.yml","message":"status: `,
			`connectors\.opensearch\.skills\[0\]\.wen: `}},
		"dangling_link": {map[string]string{
			"apps/x.md":      app("x", "links: [{ to: ghost }, { to: Order-Service }]\n"),
			"+workspace.yml": "connectors: { opensearch: { app: nowhere } }\n",
		}, []string{`workspace.yml","message":"connectors\.opensearch\.app: `, `apps/x.md","message":"links\[0\]\.to: `}},
		"duplicate_alias": {map[string]string{
			"apps/x.md": app("x", "aliases: [shared, payments]\n"),
			"apps/y.md": app("y", "aliases: [Shared]\n"),
		}, []string{`apps/x.md","message":"aliases\[1\]: `, `apps/y.md","message":"aliases\[0\]: `}},
		"duplicate_repo_path": {map[string]string{
			"apps/x.md": app("x", "repo: orders\npath: ./web\n"),
			"apps/y.md": app("y", "repo: orders\npath: web/\n"),
		}, []string{`apps/y.md","message":"path: .*apps/x.md`}},
		"unknown_repo": {map[string]string{
			"apps/x.md": app("x", "repo: nope\n"),
		}, []string{`apps/x.md","message":"repo: `}},
		"unknown_connector": {map[string]string{
			"apps/x.md":      app("x", "connections: [{ role: logs, connector: opensaerch }]\n"),
			"+workspace.yml": "connectors: { opensearch: {} }\n",
		}, []string{`apps/x.md","message":"connections\[0\]\.connector: `}},
		"doc_without_target": {map[string]string{
			"apps/x.md": app("x", "docs: [{ title: Runbook }]\n"),
		}, []string{`apps/x.md","message":"docs\[0\]: `}},
		"possible_secret": {map[string]string{
			"apps/x.md": app("x", "connections:\n  - role: logs\n    connector: u\n    info: { password: hunter2hunter2, url: \"postgres://a:hunter2@h/x\", token: env:OK }\n") +
				"PGPASSWORD=hunter2\n",
			"tasks/T-1.md": "---\ntitle: t\n---\nghp_abcdefghij0123456789\n",
		}, []string{`apps/x.md","message":"connections\[0\]\.info\.password: `, `connections\[0\]\.info\.url: `, `apps/x.md","message":"body: `,
			`tasks/T-1.md","message":"body: `}},
	} {
		t.Run(code, func(t *testing.T) {
			s := newSandbox(t)
			for name, text := range c.files {
				if rest, appending := strings.CutPrefix(name, "+"); appending {
					name, text = rest, s.read("ctx/"+rest)+text
				}
				s.write("ctx/"+name, text)
			}
			s.checkReports(append(c.wants, `"code":"`+code+`"`)...)
			out := s.run("check").stdout
			if strings.Count(out, `"code":`) != strings.Count(out, `"code":"`+code+`"`) || strings.Contains(out, "hunter2") ||
				strings.Contains(out, "ghp_") || strings.Contains(out, "token: ") {
				t.Errorf("other codes or a secret: %s", out)
			}
		})
	}
}

func TestContentProblemsDoNotMarkAnswersAsBroken(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "links: [{ to: ghost }]\n"))
	if out := s.ok("apps"); strings.Contains(out, "have errors") {
		t.Errorf("apps = %s", out)
	}
}

func TestCheckPassesWhatOnlyNamesASecret(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/x.md", app("x", "connections:\n  - role: logs\n    connector: u\n    info: { token_env: ORDERS_TOKEN, secret_name: db, token_type: opaque, "+
		"api_key_header: X-Key, password_file: /run/pw, password: \"${PGPASSWORD}\", token: \"<your token>\" }\n")+
		"password=${PGPASSWORD}\nPGPASSWORD=$PGPASSWORD\ntoken: <your token>\nThe api_key: required.\nsee the password: see the vault\n")
	if out := s.run("check").stdout; strings.Contains(out, "possible_secret") {
		t.Errorf("check = %s", out)
	}
}
