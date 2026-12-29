package repo_test

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"constellation/internal/model"
	. "constellation/internal/store/repo"
)

func appText(frontmatter string) (model.App, error) {
	return ParseApp("apps/orders.md", "---\n"+frontmatter+"\n---\n")
}

// contextCopy is a writable copy of the fixture context.
func contextCopy(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	if err := os.CopyFS(dir, os.DirFS("../../testdata/ctx")); err != nil {
		t.Fatal(err)
	}
	return dir
}

func write(t *testing.T, file, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestParseAppDefaults(t *testing.T) {
	app, err := appText("name: orders\nlinks:\n  - to: payments")
	if err != nil {
		t.Fatal(err)
	}
	want := model.Link{To: "payments", Type: "calls",
		Origin:      model.Origin{By: "person", Status: "current", Evidence: []model.Evidence{}},
		Attachments: model.Attachments{Skills: []model.Entry{}}}
	if !reflect.DeepEqual(app.Links[0], want) {
		t.Errorf("link = %+v, want %+v", app.Links[0], want)
	}
}

func TestParseAppReadsLinkSkillsAndEvidence(t *testing.T) {
	text, err := os.ReadFile("../../testdata/ctx/apps/orders.md")
	if err != nil {
		t.Fatal(err)
	}
	app, err := ParseApp("apps/orders.md", string(text))
	if err != nil {
		t.Fatal(err)
	}
	link := app.Links[0]
	if len(link.Skills) != 2 || link.Evidence[0].Line == nil || *link.Evidence[0].Line != 11 {
		t.Errorf("link = %+v, want 2 skills and evidence at line 11", link)
	}
}

func TestParseAppRejects(t *testing.T) {
	const badSkills = "[{ do: q, skill: ../x, when: w }]"
	for name, c := range map[string]struct{ frontmatter, want, secret string }{
		"literal secret":    {"name: orders\nconnections:\n  - { role: logs, connector: opensearch, auth: sk-abc }", "connections[0].auth", "sk-abc"},
		"name not the file": {"name: payments", "name:", ""},
		"YAML error":        {"name: orders\ndescription: *hunter22", "invalid YAML", "hunter22"},
		"skill leaving dir": {"name: orders\nlinks:\n  - { to: payments, skills: " + badSkills + " }", "links[0].skills[0].skill", ""},
	} {
		_, err := appText(c.frontmatter)
		if err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%s: error = %v, want %q", name, err, c.want)
		} else if c.secret != "" && strings.Contains(err.Error(), c.secret) {
			t.Errorf("%s: error quotes the file: %v", name, err)
		}
	}
}

func TestLoadReportsOneBadFileAndLoadsTheRest(t *testing.T) {
	dir := contextCopy(t)
	write(t, filepath.Join(dir, "apps/broken.md"), "---\nname: [broken\n---\n")
	ctx, err := Load(dir)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, app := range ctx.Apps {
		names = append(names, app.Name)
	}
	if got := strings.Join(names, " "); got != "orders payments web-checkout" {
		t.Errorf("apps = %q", got)
	}
	if len(ctx.Problems) != 1 || ctx.Problems[0].File != "apps/broken.md" {
		t.Errorf("problems = %+v", ctx.Problems)
	}
	if ctx.Workspace.Team != "acme" {
		t.Errorf("team = %q", ctx.Workspace.Team)
	}
}

func TestNoteTitleFromFrontmatterThenHeadingThenFileName(t *testing.T) {
	dir := contextCopy(t)
	write(t, filepath.Join(dir, "decisions/0007-keys.md"), "# Idempotency keys\n\nUse them.\n")
	write(t, filepath.Join(dir, "tasks/t-1.md"), "---\ntitle: Ship it\n---\nbody\n")
	write(t, filepath.Join(dir, "tasks/t-2.md"), "no heading\n")
	ctx, err := Load(dir)
	if err != nil {
		t.Fatal(err)
	}
	var got [][2]string
	for _, n := range ctx.Notes {
		got = append(got, [2]string{n.Kind, n.Title})
	}
	want := [][2]string{{"decision", "Idempotency keys"}, {"task", "Ship it"}, {"task", "t-2"}}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("notes = %v, want %v", got, want)
	}
}

func TestParseEmptyWorkspace(t *testing.T) {
	ws, err := ParseWorkspace("")
	if err != nil {
		t.Fatal(err)
	}
	if ws.Repos == nil || ws.Connectors == nil || ws.Parties == nil ||
		len(ws.Repos)+len(ws.Connectors)+len(ws.Parties) != 0 || ws.Statuses != nil || ws.Roles != nil || ws.Team != "" {
		t.Errorf("workspace = %+v, want only empty maps", ws)
	}
}

func TestConnectorsCarrySkillLists(t *testing.T) {
	ws, err := ParseWorkspace("connectors:\n  d:\n    skills: [{ do: query, skill: docker-logs, when: logs }]\n  e: {}\n")
	if err != nil {
		t.Fatal(err)
	}
	want := []model.Entry{{Do: "query", Skill: "docker-logs", When: "logs"}}
	if got := ws.Connectors["d"].Skills; !reflect.DeepEqual(got, want) {
		t.Errorf("skills = %+v, want %+v", got, want)
	}
	if got := ws.Connectors["e"].Skills; got == nil || len(got) != 0 {
		t.Errorf("skills of an empty connector = %#v, want an empty list", got)
	}
}

func TestConnectorSkillCannotLeaveSkillsDirectory(t *testing.T) {
	_, err := ParseWorkspace("connectors: { d: { skills: [{ do: q, skill: ../x, when: w }] } }\n")
	if err == nil || !strings.Contains(err.Error(), "connectors.d.skills[0].skill") {
		t.Errorf("error = %v", err)
	}
}

func TestUserConfigBeatsAncestorWorkspace(t *testing.T) {
	root := t.TempDir()
	nested := filepath.Join(root, "tree/sub")
	if err := os.MkdirAll(nested, 0o755); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(root, "tree/workspace.yml"), "")
	write(t, filepath.Join(root, "config/cstl/config.json"), `{"context":"`+filepath.Join(root, "from-config")+`"}`)
	t.Setenv("HOME", root)
	at := func(name string) string { return filepath.Join(root, name) }
	for _, c := range []struct{ name, flag, env, xdg, cwd, want string }{
		{"flag", at("from-flag"), at("from-env"), at("config"), nested, at("from-flag")},
		{"environment", "", at("from-env"), at("config"), nested, at("from-env")},
		{"user config over a workspace above cwd", "", "", at("config"), nested, at("from-config")},
		{"workspace above cwd without a config", "", "", "", nested, at("tree")},
		{"nothing", "", "", "", root, ""},
	} {
		t.Setenv(model.EnvContext, c.env)
		t.Setenv("XDG_CONFIG_HOME", c.xdg)
		if got := ResolveContextDir(c.flag, c.cwd); got != c.want {
			t.Errorf("%s: ResolveContextDir = %q, want %q", c.name, got, c.want)
		}
	}
}

func TestInitIgnoresTheLockFile(t *testing.T) {
	root := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(root, "config"))
	dir := filepath.Join(root, "ctx")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	ignore := filepath.Join(dir, ".gitignore")
	if err := os.WriteFile(ignore, []byte("*.swp"), 0o644); err != nil {
		t.Fatal(err)
	}
	// Twice: the line is added once, also to a context that exists.
	for range 2 {
		if _, err := Init(dir, false); err != nil {
			t.Fatal(err)
		}
	}
	text, err := os.ReadFile(ignore)
	if err != nil || string(text) != "*.swp\n.cstl.lock\n" {
		t.Errorf(".gitignore = %q, %v", text, err)
	}
}
