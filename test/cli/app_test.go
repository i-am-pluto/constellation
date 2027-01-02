package cli_test

import (
	"os"
	"reflect"
	"strings"
	"testing"
)

const hubApp = `---
name: hub
repo: hub
docs:
  - { title: Guide, path: CLAUDE.md }
deployments:
  - { name: hub, legacy: [deployment:hub], legacy_props: { a: b } }
connections:
  - { role: logs, connector: docker-logs }
legacy: [application:hub]
---
From the previous graph.
`

func hubSandbox(t *testing.T) *sandbox {
	s := newSandbox(t)
	s.write("ctx/apps/hub.md", hubApp)
	s.write("ctx/workspace.yml", "repos:\n  hub: { path: ../hub }\n  orders: { path: ../orders }\n"+
		"connectors:\n  docker-logs:\n    legacy: [x]\n    skills: [{ do: query, skill: opensearch-errors, when: reading logs }]\n")
	s.mkdir("hub/web")
	s.mkdir("orders")
	return s
}

type appOut struct {
	App struct {
		Docs        []struct{ Path string }
		Links       []map[string]any
		Connections []struct{ Skills []map[string]any }
	}
	Repos map[string]string
}

func TestAppAgreesWithHow(t *testing.T) {
	s := hubSandbox(t)
	s.write("ctx/apps/hub.md", strings.Replace(hubApp, "legacy: [application:hub]\n", "links: [{ to: order-service }]\n", 1))
	how := decode[struct {
		Connections []struct{ Skills []map[string]any }
	}](s, "how", "hub", "logs")
	app := decode[appOut](s, "app", "hub").App
	if len(app.Connections[0].Skills) != 1 || !reflect.DeepEqual(app.Connections[0].Skills, how.Connections[0].Skills) {
		t.Errorf("app skills = %v, how skills = %v", app.Connections[0].Skills, how.Connections[0].Skills)
	}
	// The same names as `links`, not the text of the file.
	if len(app.Links) != 1 || app.Links[0]["to"] != "orders" {
		t.Errorf("links = %v", app.Links)
	}
}

func TestPathsAreAbsolute(t *testing.T) {
	s := hubSandbox(t)
	app := decode[appOut](s, "app", "hub")
	if app.Repos["hub"] != s.abs("hub") || app.App.Docs[0].Path != s.abs("hub/CLAUDE.md") {
		t.Errorf("repos = %v, docs = %v", app.Repos, app.App.Docs)
	}
	s.write("ctx/decisions/adr.md", "# Zebra decision\n")
	s.ok("task", "add", "Zebra task")
	s.write("ctx/apps/zed.md", "---\nname: zed\ndescription: zebra\n---\n")
	s.write("ctx/skills/zebra-skill/SKILL.md", "# skill\n")
	s.write("ctx/agents/zebra-agent.md", "---\nname: zebra-agent\ndescription: d\n---\nbody\n")
	s.write("ctx/plugins/zebra-plugin/plugin.yml", "source: a@b\n")
	got := decode[struct {
		Hits      []struct{ Kind, ID, Path string }
		Truncated *bool
	}](s, "search", "zebra")
	paths := map[string]string{}
	for _, h := range got.Hits {
		paths[h.Kind] = h.Path
		if (h.ID == "T-1") != (h.Kind == "task") {
			t.Errorf("hit = %+v", h)
		}
	}
	want := map[string]string{
		"app": s.abs("ctx/apps/zed.md"), "decision": s.abs("ctx/decisions/adr.md"), "task": s.abs("ctx/tasks/T-1.md"),
		"skill": s.abs("ctx/skills/zebra-skill/SKILL.md"), "agent": s.abs("ctx/agents/zebra-agent.md"),
		"plugin": s.abs("ctx/plugins/zebra-plugin/plugin.yml"),
	}
	if !reflect.DeepEqual(paths, want) || got.Truncated == nil || *got.Truncated {
		t.Errorf("paths = %v, truncated = %v", paths, got.Truncated)
	}
	for i := range 21 {
		s.write("ctx/decisions/many-"+string(rune('a'+i))+".md", "quagga\n")
	}
	assertContains(t, s.ok("search", "quagga"), `"truncated":true`)
}

func TestAppOmitsImportResidue(t *testing.T) {
	s := hubSandbox(t)
	out := s.ok("app", "hub")
	if strings.Contains(out, "legacy") || strings.Contains(out, "previous graph") {
		t.Errorf("app = %s", out)
	}
	assertContains(t, s.ok("app", "hub", "--full"), "previous graph")
	if how := s.ok("how", "hub", "logs"); strings.Contains(how, "legacy") {
		t.Errorf("how = %s", how)
	}
}

func TestDotIsCurrentApp(t *testing.T) {
	s := hubSandbox(t)
	for _, args := range [][]string{{"app", "."}, {"links", "."}, {"how", ".", "logs"}} {
		out := s.runIn(s.abs("hub/web"), args...)
		if out.code != 0 || !strings.Contains(out.stdout, `"found":true`) || !strings.Contains(out.stdout, `"hub"`) {
			t.Errorf("%v: %s%s", args, out.stdout, out.stderr)
		}
	}
	assertContains(t, s.ok("app", "."), `"found":false`, `"reason":"unknown_app"`)
}

func TestHereInLinkedWorktree(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "repos:\n  mono: { path: ../mono }\n")
	s.write("ctx/apps/web.md", "---\nname: web\nrepo: mono\npath: web\n---\n")
	s.write("ctx/apps/api.md", "---\nname: api\nrepo: mono\npath: api\n---\n")
	s.mkdir("mono/web")
	for name, outside := range map[string]string{"away": "trees/away", "nested": "mono/.trees/nested"} {
		gitDir := "mono/.git/worktrees/" + name
		s.write(gitDir+"/commondir", "../..\n")
		s.write(outside+"/.git", "gitdir: "+s.abs(gitDir)+"\n")
		// `new` is only on the worktree's branch.
		s.mkdir(outside + "/web/new")
		out := s.runIn(s.abs(outside+"/web/new"), "here")
		if !strings.Contains(out.stdout, `"app":"web"`) || !strings.Contains(out.stdout, `"repo":"mono"`) {
			t.Errorf("here in %s: %s%s", outside, out.stdout, out.stderr)
		}
	}
}

func TestDotKeepsFileBroken(t *testing.T) {
	// The second file is not named like its repo.
	for _, name := range []string{"hub", "portal"} {
		s := hubSandbox(t)
		if err := os.Remove(s.abs("ctx/apps/hub.md")); err != nil {
			t.Fatal(err)
		}
		s.write("ctx/apps/"+name+".md", "---\nname: "+name+"\nrepo: hub\nlinks: [\n---\n")
		for _, args := range [][]string{{"app", "."}, {"links", "."}, {"how", ".", "logs"}} {
			out := s.runIn(s.abs("hub/web"), args...)
			assertContains(t, out.stdout, `"reason":"file_broken"`, name+".md")
		}
	}
}

func TestNoAnswerShowsASecret(t *testing.T) {
	s := newSandbox(t)
	const secret = "Zq9xxSECRET"
	s.write("ctx/workspace.yml", "repos:\n  hub: { path: ../hub }\nconnectors:\n  db: { api_key: "+secret+", note: \"password="+secret+"\" }\n"+
		"roles:\n  - { name: logs, description: \"token="+secret+"\" }\n")
	app := "---\nname: hub\nrepo: hub\ndescription: zebra password=" + secret + "\n" +
		"docs:\n  - { title: T, url: \"https://u:" + secret + "@h/x\" }\n" +
		"deployments:\n  - { name: hub, client_secret: " + secret + " }\n" +
		"links:\n  - { to: hub2, via: \"password=" + secret + "\", info: { password: " + secret + " } }\n" +
		"connections:\n  - { role: logs, connector: db, info: \"token: " + secret + "\", skills: [{ do: q, skill: s, when: \"secret=" + secret + "\" }] }\n" +
		"facts:\n  - { fact: \"api_key=" + secret + "\" }\n---\nzebra password=" + secret + "\n"
	s.write("ctx/apps/hub.md", app)
	s.write("ctx/apps/hub2.md", "---\nname: hub2\n---\n")
	s.write("ctx/decisions/adr.md", "# zebra token="+secret+"\n\n"+strings.Repeat("x", 80)+" password="+secret+" zebra\n")
	task := "---\ntitle: zebra password=" + secret + "\n---\nzebra password=" + secret + "\n"
	s.write("ctx/tasks/T-1.md", task)
	s.write("ctx/skills/s/SKILL.md", "---\ndescription: zebra password="+secret+"\n---\n")
	for _, args := range [][]string{
		{"apps"}, {"app", "hub", "--full"}, {"links", "hub"}, {"how", "hub", "logs"}, {"how", "hub", "hub2"},
		{"how", "hub", "docs"}, {"how", "hub", "runtime"},
		{"search", "zebra"}, {"search", secret}, {"tasks"}, {"task", "T-1"}, {"skills"}, {"roles"},
		{"task", "add", "new password=" + secret, "--body", "password=" + secret},
		{"task", "move", "T-1", "review", "--note", "password=" + secret},
		{"role", "add", "x", "--description", "password=" + secret},
	} {
		out := s.ok(args...)
		// A hit's title may hold what was asked for only as `[redacted]`.
		if strings.Contains(out, secret) {
			t.Errorf("%v shows the secret: %s", args, out)
		}
	}
	if s.read("ctx/apps/hub.md") != app {
		t.Error("the app file changed")
	}
	// Writes keep what was written.
	assertContains(t, s.read("ctx/tasks/T-1.md"), "title: zebra password="+secret, "zebra password="+secret, "- password="+secret)
	assertContains(t, s.read("ctx/tasks/T-2.md"), "new password="+secret)
}

func TestAppSaysItLeftTheBodyOut(t *testing.T) {
	s := hubSandbox(t)
	assertContains(t, s.ok("app", "hub"), `"has_body":true`)
	if full := s.ok("app", "hub", "--full"); strings.Contains(full, "has_body") {
		t.Errorf("app --full = %s", full)
	}
	s.write("ctx/apps/bare.md", "---\nname: bare\n---\n")
	if bare := s.ok("app", "bare"); strings.Contains(bare, "has_body") {
		t.Errorf("app bare = %s", bare)
	}
}
