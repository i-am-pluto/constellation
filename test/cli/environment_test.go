package cli_test

// environment.md and `placement`, as the command answers with them.

import (
	"fmt"
	"os"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
)

const teamEnvironment = `---
levels: [stability, cluster]
targets:
  - { stability: prod, cluster: p1 }
  - { stability: prod, cluster: p2 }
  - { stability: dev, cluster: d1 }
source: { info: ask the inventory, auth: env:INVENTORY_TOKEN }
---
Rollouts go through zanzibar first.
`

// placedApps is a graph of these apps beside teamEnvironment.
func placedApps(t *testing.T, apps map[string]string) *sandbox {
	t.Helper()
	s := graphOf(t, "{}\n", apps)
	s.write("ctx/environment.md", teamEnvironment)
	return s
}

func TestEnv(t *testing.T) {
	s := newSandbox(t)
	type answer = model.EnvironmentAnswer
	absent := decode[answer](s, "env")
	if absent.Found || absent.Reason != "no_environment" || absent.File != s.context+"/environment.md" || absent.Environment != nil {
		t.Errorf("absent: %+v", absent)
	}

	s.write("ctx/environment.md", teamEnvironment)
	found := decode[answer](s, "env")
	if !found.Found || found.Reason != "" || found.Environment == nil ||
		!slices.Equal(found.Levels, []string{"stability", "cluster"}) || len(found.Targets) != 3 ||
		found.Source == nil || found.Source.Auth != "env:INVENTORY_TOKEN" || !strings.Contains(found.Body, "zanzibar") {
		t.Errorf("found: %+v", found)
	}

	s.write("ctx/environment.md", "---\nlevels: []\n---\n")
	broken := decode[answer](s, "env")
	if broken.Found || broken.Reason != "file_broken" || broken.File != s.context+"/environment.md" || broken.Environment != nil {
		t.Errorf("broken: %+v", broken)
	}
	// The rest of the context still answers.
	s.ok("app", "orders")
	s.checkReports(`environment\.md`, `levels`)
}

func TestEnvRedactsSecrets(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [a]\nsource: { info: { password: hunter2 } }\n---\npassword=hunter3\n")
	if out := s.ok("env"); strings.Contains(out, "hunter") || !strings.Contains(out, "[redacted]") {
		t.Errorf("env = %s", out)
	}
	s.checkReports(`possible_secret`, `environment\.md`, `source\.info\.password`)
}

func TestHowRuntimeAddsPlacement(t *testing.T) {
	s := placedApps(t, map[string]string{
		"listed": "placement:\n  targets:\n    - { where: { stability: [prod] }, info: \"namespace shop\" }\n" +
			"    - { where: { cluster: [nowhere] } }\n" +
			"connections:\n  - { role: logs, connector: c, read_only_commands: [\"echo <cluster>\"] }\n" +
			"  - { role: runtime, connector: k, read_only_commands: [\"kubectl --context <cluster> get pods\"] }\n",
		"asks":    "placement: { lookup: { info: app in the inventory, read_only_commands: [\"echo <cluster>\"] } }\n",
		"offline": "placement: { none: runs on a laptop }\n",
	})
	how := decode[model.How](s, "how", "listed", "runtime")
	if !how.Found || how.Placement == nil || len(how.Placement.Targets) != 2 {
		t.Fatalf("how = %+v", how)
	}
	first, second := how.Placement.Targets[0], how.Placement.Targets[1]
	if len(first.Matched) != 2 || first.Matched[0]["cluster"] != "p1" || first.Matched[1]["cluster"] != "p2" ||
		first.Info != "namespace shop" || len(second.Matched) != 0 {
		t.Errorf("placement = %+v", how.Placement)
	}
	// Commands are shown as written.
	if len(how.Connections) != 1 || !slices.Equal(how.Connections[0].ReadOnlyCommands, []string{"kubectl --context <cluster> get pods"}) {
		t.Errorf("connections = %+v", how.Connections)
	}
	assertContains(t, s.ok("app", "listed"), `"kubectl --context <cluster> get pods"`)
	if out := s.ok("how", "listed", "logs"); strings.Contains(out, `"placement"`) {
		t.Errorf("how logs = %s", out)
	}

	// Placement alone answers, with no runtime connection or deployments.
	if asks := decode[model.How](s, "how", "asks", "runtime"); !asks.Found || asks.Placement == nil ||
		asks.Placement.Lookup == nil || !slices.Equal(asks.Placement.Lookup.ReadOnlyCommands, []string{"echo <cluster>"}) {
		t.Errorf("lookup: %+v", asks)
	}
	if offline := decode[model.How](s, "how", "offline", "runtime"); !offline.Found || offline.Placement == nil ||
		offline.Placement.None != "runs on a laptop" {
		t.Errorf("none: %+v", offline)
	}
	// Placement does not close the runtime gap.
	gaps := decode[struct {
		App struct {
			NotRecorded []string `json:"not_recorded"`
		}
	}](s, "app", "asks")
	if !slices.Contains(gaps.App.NotRecorded, "runtime") {
		t.Errorf("not_recorded = %v", gaps.App.NotRecorded)
	}
}

func TestHowRuntimeWithABrokenEnvironmentStillShowsPlacement(t *testing.T) {
	s := placedApps(t, map[string]string{"a": "placement: { targets: [{ where: {} }] }\n"})
	s.write("ctx/environment.md", "broken\n")
	how := decode[model.How](s, "how", "a", "runtime")
	if !how.Found || how.Placement == nil || len(how.Placement.Targets) != 1 || how.Placement.Targets[0].Matched != nil {
		t.Errorf("how = %+v", how)
	}
}

func TestGraphShowCarriesPlacement(t *testing.T) {
	s := placedApps(t, map[string]string{
		"a": "placement: { targets: [{ where: { stability: [prod, dev], cluster: [p1] } }, { where: {} }] }\n" +
			"links: [{ to: b }, { to: c }, { to: d }]\n",
		"b": "placement: { lookup: { info: ask } }\n",
		"c": "placement: { none: laptop }\n",
		"d": "",
		"e": "placement: { targets: [{ where: { cluster: ['x\"]; click <b>'] } }] }\n",
	})
	view := decode[model.GraphView](s, "graph", "show")
	a, b, c, d := node(t, view, "a"), node(t, view, "b"), node(t, view, "c"), node(t, view, "d")
	if a.Placement == nil || len(a.Placement.Targets) != 2 || b.Placement == nil || b.Placement.Lookup == nil ||
		c.Placement == nil || c.Placement.None != "laptop" || d.Placement != nil {
		t.Errorf("nodes = %+v", view.Nodes)
	}

	drawn := s.ok("graph", "show", "--format", "mermaid")
	line := func(name string) string {
		for l := range strings.Lines(drawn) {
			if strings.Contains(l, `["`+name+`<br/>`) || strings.Contains(l, `["`+name+`"]`) {
				return l
			}
		}
		t.Fatalf("no node %s in %s", name, drawn)
		return ""
	}
	assertContains(t, line("a"), "runs on: cluster: p1, stability: prod, dev<br/>and: every target")
	assertContains(t, line("b"), "runs on: looked up")
	for _, name := range []string{"c", "d"} {
		if l := line(name); strings.Contains(l, "runs on") {
			t.Errorf("%s: %s", name, l)
		}
	}
	// A value cannot end the label.
	if l := line("e"); strings.Contains(l, `x"]`) || strings.Contains(l, "<b>") {
		t.Errorf("unescaped: %s", l)
	}
}

func TestSearchFindsEnvironmentAndPlacements(t *testing.T) {
	s := placedApps(t, map[string]string{
		"a": "placement: { targets: [{ where: { cluster: [qqcluster] }, info: namespace walrus }] }\n",
		"b": "placement: { lookup: { info: ask the narwhal, read_only_commands: [\"echo ocelot\"] } }\n",
		"c": "placement: { none: runs on an abacus }\n",
	})
	type hits struct{ Hits []model.Hit }
	for word, ref := range map[string]string{
		"zanzibar": "environment.md", "qqcluster": "a", "walrus": "a", "narwhal": "b", "ocelot": "b", "abacus": "c",
	} {
		out := s.ok("search", word)
		got := decode[hits](s, "search", word).Hits
		if len(got) != 1 || !strings.Contains(out, ref) {
			t.Errorf("search %s = %s", word, out)
		} else if ref == "environment.md" && (got[0].Kind != "environment" || got[0].Path != s.context+"/environment.md") {
			t.Errorf("environment hit = %+v", got[0])
		}
	}
}

func TestEditingEnvironmentReindexes(t *testing.T) {
	s := newSandbox(t)
	count := func(word string) int {
		return len(decode[struct{ Hits []model.Hit }](s, "search", word).Hits)
	}
	if count("zanzibar") != 0 {
		t.Fatal("found before it was written")
	}
	s.write("ctx/environment.md", teamEnvironment)
	if count("zanzibar") != 1 {
		t.Error("an added environment.md is not indexed")
	}
	s.write("ctx/environment.md", strings.Replace(teamEnvironment, "zanzibar", "marmoset-canary", 1))
	if count("zanzibar") != 0 || count("marmoset") != 1 {
		t.Error("an edited environment.md is not reindexed")
	}
	if err := os.Remove(s.abs("ctx/environment.md")); err != nil {
		t.Fatal(err)
	}
	if count("marmoset") != 0 {
		t.Error("a removed environment.md is still found")
	}
}

func TestCheckEnvironment(t *testing.T) {
	const listed = "placement: { targets: [{ where: { cluster: [p1] } }] }\n"
	env := func(more string) string { return "---\nlevels: [cluster]\n" + more + "---\n" }
	for name, c := range map[string]struct {
		environment, placement string
		wants                  []string
	}{
		"unreadable environment": {"---\nlevels: [\n---\n", "", []string{`environment\.md`}},
		"unreadable placement":   {env(""), "placement: {}\n", []string{`apps/x\.md`, `exactly one of`}},
		"unknown key":            {env("level: x\n"), "", []string{`unknown_key`, `environment\.md`, `level`}},
		"source has no commands": {env("source: { info: x, read_only_commands: [ls] }\n"), "",
			[]string{`unknown_key`, `source\.read_only_commands`}},
		"unknown placement key": {env("targets: [{ cluster: p1 }]\n"),
			"placement: { targets: [{ where: {}, inof: x }] }\n", []string{`unknown_key`, `placement\.targets\[0\]\.inof`}},
		"secret in a placement": {env(""), "placement: { lookup: { read_only_commands: [\"curl -H 'Authorization: Bearer LEAKtoken3' h\"] } }\n",
			[]string{`possible_secret`, `placement\.lookup\.read_only_commands\[0\]`}},
		"undeclared level in a target": {env("targets: [{ cluster: p1, zone: a }]\n"), "",
			[]string{`unknown_level`, `targets\[0\]\.zone`}},
		"undeclared level in where": {env("targets: [{ cluster: p1 }]\n"),
			"placement: { targets: [{ where: { zone: [a] } }] }\n", []string{`unknown_level`, `placement\.targets\[0\]\.where\.zone`}},
		"repeated target": {env("targets: [{ cluster: p1 }, { cluster: p2 }, { cluster: p1 }]\n"), "",
			[]string{`duplicate_target`, `targets\[2\]`}},
		"value no target has": {env("targets: [{ cluster: p1 }]\n"),
			"placement: { targets: [{ where: { cluster: [p1, p9] } }] }\n", []string{`unmatched_target`, `where\.cluster\[1\]`}},
		"environment lists no targets": {env(""), listed, []string{`unmatched_target`, `placement\.targets`}},
		"no environment":               {"", listed, []string{`no_environment`, `placement\.targets`}},
	} {
		t.Run(name, func(t *testing.T) {
			s := newSandbox(t)
			if c.environment != "" {
				s.write("ctx/environment.md", c.environment)
			}
			s.write("ctx/apps/x.md", app("x", c.placement))
			s.checkReports(c.wants...)
			if out := s.run("check").stdout; strings.Contains(out, "LEAK") {
				t.Errorf("secret in %s", out)
			}
		})
	}
}

func TestCheckPassesAValidEnvironment(t *testing.T) {
	s := placedApps(t, map[string]string{
		"a": "placement: { targets: [{ where: { stability: [prod], cluster: [p1, p2] }, info: ns }, { where: {} }] }\n",
		"b": "placement: { lookup: { info: ask, auth: env:T, read_only_commands: [ls] } }\n",
		"c": "placement: { none: laptop }\n",
	})
	if out := s.ok("check"); !strings.Contains(out, `"problems":[]`) {
		t.Errorf("check = %s", out)
	}
	// Without an environment, only listed targets need one.
	if err := os.Remove(s.abs("ctx/environment.md")); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(s.abs("ctx/apps/a.md")); err != nil {
		t.Fatal(err)
	}
	s.ok("check")
}

// Two targets are the same only when each level has the same value, whatever a value looks like.
func TestCheckDoesNotTakeDifferentTargetsForRepeats(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [a, b]\ntargets:\n  - { a: \"x b:y\" }\n  - { a: x, b: y }\n---\n")
	if out := s.run("check").stdout; strings.Contains(out, "duplicate_target") {
		t.Errorf("check = %s", out)
	}
}

func dryRun(s *sandbox, app string) model.LoopResult {
	s.t.Helper()
	return decode[model.LoopResult](s, "loop", "schedule", "health", "--app", app, "--dry-run")
}

func skippedWhy(t *testing.T, plan model.LoopResult, command, why string) {
	t.Helper()
	n := 0
	for _, skipped := range plan.Skipped {
		if skipped.Command == command && strings.Contains(skipped.Why, why) {
			n++
		}
	}
	if n != 1 {
		t.Errorf("%q skipped because %q %d times in %+v", command, why, n, plan.Skipped)
	}
}

func TestLoopExpandsWithThePlacementOfTheRecordingApp(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", teamEnvironment)
	s.write("ctx/apps/shop.md", app("shop", `placement: { targets: [{ where: { stability: [prod] } }] }
links:
  - { to: db, read_only_commands: ["echo link <cluster>"] }
  - { to: bare }
connections:
  - { role: logs, connector: c, read_only_commands: ["echo logs <cluster> --since <window>"] }
  - { role: metrics, connector: c, read_only_commands: ["echo <zone>"] }
  - { role: comms, connector: c, read_only_commands: ["<cluster> status"] }
`))
	s.write("ctx/apps/db.md", app("db", `placement:
  targets: [{ where: { cluster: [d1] } }]
connections:
  - { role: runtime, connector: c, read_only_commands: ["echo db <cluster>"] }
  - { role: alerts, connector: c, read_only_commands: ["echo alerts <stability>"] }
  - { role: logs, connector: c, read_only_commands: ["echo db logs <cluster>"] }
`))
	s.write("ctx/apps/bare.md", app("bare",
		"connections:\n  - { role: runtime, connector: c, read_only_commands: [\"echo bare <cluster>\"] }\n"))

	plan := dryRun(s, "shop")
	want := []string{
		"echo logs p1 --since 24h", "echo logs p2 --since 24h",
		"echo link p1", "echo link p2", "echo db d1", "echo alerts dev",
	}
	if !slices.Equal(plan.Allow, want) {
		t.Errorf("allow = %q, want %q", plan.Allow, want)
	}
	skippedWhy(t, plan, "echo <zone>", "<zone> is not a level")
	skippedWhy(t, plan, "<cluster> status", "program")
	skippedWhy(t, plan, "echo bare <cluster>", "no placement")
	// A dependency's runtime and alerts commands do not make the app's own readable.
	for role, blind := range map[string]bool{"logs": false, "metrics": true, "comms": true, "runtime": true, "alerts": true} {
		if slices.Contains(plan.Blind, role) != blind {
			t.Errorf("blind = %v, %s should be %v", plan.Blind, role, blind)
		}
	}
	assertContains(t, s.ok("loop", "show", "health", "--app", "shop"), "    echo logs p2 --since 24h\n", "    echo db d1\n")
}

func TestLoopSeesARoleThroughItsExpansion(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", teamEnvironment)
	commands := "connections:\n  - { role: runtime, connector: c, read_only_commands: [\"echo <cluster>\"] }\n"
	s.write("ctx/apps/placed.md", app("placed", "placement: { targets: [{ where: {} }] }\n"+commands))
	s.write("ctx/apps/unplaced.md", app("unplaced", commands))
	if plan := dryRun(s, "placed"); slices.Contains(plan.Blind, "runtime") || len(plan.Allow) != 3 {
		t.Errorf("placed: %+v", plan)
	}
	if plan := dryRun(s, "unplaced"); !slices.Contains(plan.Blind, "runtime") || len(plan.Allow) != 0 {
		t.Errorf("unplaced: %+v", plan)
	}
}

func TestLoopDoesNotUseLookupCommands(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", teamEnvironment)
	s.write("ctx/apps/asks.md", app("asks", "placement: { lookup: { read_only_commands: [\"echo lookup\"] } }\n"+
		"connections:\n  - { role: runtime, connector: c, read_only_commands: [\"echo <cluster>\"] }\n"))
	plan := dryRun(s, "asks")
	if len(plan.Allow) != 0 || len(plan.Skipped) != 1 {
		t.Errorf("plan = %+v", plan)
	}
	skippedWhy(t, plan, "echo <cluster>", "looked up")
}

func TestLoopAllowsAtMost200Commands(t *testing.T) {
	s := loopSandbox(t)
	var env strings.Builder
	env.WriteString("---\nlevels: [cluster]\ntargets:\n")
	for i := range 50 {
		fmt.Fprintf(&env, "  - { cluster: c%d }\n", i)
	}
	s.write("ctx/environment.md", env.String()+"---\n")
	var commands strings.Builder
	commands.WriteString("placement: { targets: [{ where: {} }] }\nconnections:\n  - role: logs\n    connector: c\n    read_only_commands:\n")
	// 200 distinct commands, one repeated entry that costs nothing, then a role past the cap.
	for i := range 4 {
		fmt.Fprintf(&commands, "      - echo %d <cluster>\n", i)
	}
	commands.WriteString("      - echo 0 <cluster>\n")
	commands.WriteString("  - { role: metrics, connector: c, read_only_commands: [\"echo more <cluster>\"] }\n")
	s.write("ctx/apps/big.md", app("big", commands.String()))

	plan := dryRun(s, "big")
	if len(plan.Allow) != 200 || len(plan.Skipped) != 50 || plan.Allow[199] != "echo 3 c49" {
		t.Fatalf("allow %d, skipped %d", len(plan.Allow), len(plan.Skipped))
	}
	skippedWhy(t, plan, "echo more c0", "at most 200")
	skippedWhy(t, plan, "echo more c49", "at most 200")
	if slices.Contains(plan.Blind, "logs") || !slices.Contains(plan.Blind, "metrics") {
		t.Errorf("blind = %v", plan.Blind)
	}
}

// The environment and placement `help files` shows work together.
func TestHelpFilesEnvironmentExample(t *testing.T) {
	s := newSandbox(t)
	var file string
	text := map[string]string{}
	for line := range strings.Lines(s.ok("help", "files")) {
		if name := strings.TrimSpace(line); line[0] != ' ' && (strings.HasSuffix(name, ".md") || strings.HasSuffix(name, ".yml")) {
			file = name
		} else if rest, indented := strings.CutPrefix(line, "    "); indented && file != "" {
			text[file] += rest
		} else if strings.TrimSpace(line) != "" {
			file = ""
		}
	}
	for name, content := range text {
		s.write("new/"+name, content)
	}
	s.context = s.abs("new")
	if out := s.ok("check"); !strings.Contains(out, `"problems":[]`) {
		t.Errorf("check = %s", out)
	}
	if !decode[model.EnvironmentAnswer](s, "env").Found {
		t.Error("no environment in the example")
	}
	how := decode[model.How](s, "how", "orders", "runtime")
	if how.Placement == nil || len(how.Placement.Targets) != 1 || len(how.Placement.Targets[0].Matched) != 1 {
		t.Errorf("placement = %+v", how.Placement)
	}
}

func TestLoopSkipsWhatAValueWouldChoose(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [cell, cluster]\ntargets:\n  - { cell: x, cluster: sh }\n---\n")
	commands := map[string]string{
		"AWS_PROFILE=x <cluster> get": "starts with the program it runs", "env <cluster>": "starts with the program it runs", "timeout 5 <cluster>": "starts with the program it runs",
		`find /d -"<cell>"`: "flag", `echo "$<cell>"`: "a $ other than",
	}
	var list strings.Builder
	for command := range commands {
		fmt.Fprintf(&list, "      - '%s'\n", command)
	}
	s.write("ctx/apps/w.md", app("w", "placement: { targets: [{ where: {} }] }\nconnections:\n"+
		"  - role: logs\n    connector: c\n    read_only_commands:\n"+list.String()))
	plan := dryRun(s, "w")
	if len(plan.Allow) != 0 {
		t.Errorf("allow = %q", plan.Allow)
	}
	for command, why := range commands {
		skippedWhy(t, plan, command, why)
	}
}

func TestSecretsUnderSecretKeysStayOutOfAnswers(t *testing.T) {
	s := graphOf(t, "{}\n", map[string]string{
		"a": "placement: { targets: [{ where: { api_key: [LEAKLIST] } }] }\n",
	})
	s.write("ctx/environment.md", "---\nlevels: [api_key]\ntargets:\n  - { api_key: LEAKLIST }\n"+
		"source: { info: { api_key: [LEAKLIST2] } }\n---\n")
	for _, args := range [][]string{
		{"search", "api_key"}, {"graph", "show"}, {"graph", "show", "--format", "mermaid"}, {"env"}, {"how", "a", "runtime"},
	} {
		if out := s.ok(args...); strings.Contains(out, "LEAKLIST") {
			t.Errorf("%v: %s", args, out)
		}
	}
}

func TestCheckReportsValuesThatNoSingleTargetHas(t *testing.T) {
	s := placedApps(t, map[string]string{
		"x": "placement: { targets: [{ where: { stability: [dev], cluster: [p1] } }] }\n",
	})
	s.checkReports(`unmatched_target`, `apps/x\.md`, `placement\.targets\[0\]\.where`)
}

func TestHowRuntimeWarnsOfABrokenEnvironment(t *testing.T) {
	s := placedApps(t, map[string]string{"a": "placement: { targets: [{ where: {} }] }\n"})
	s.write("ctx/environment.md", "broken\n")
	how := decode[model.How](s, "how", "a", "runtime")
	if !slices.ContainsFunc(how.Warnings, func(w string) bool { return strings.Contains(w, "environment.md cannot be read") }) {
		t.Errorf("warnings = %q", how.Warnings)
	}
}

func TestHowWarnsWhereAPlacementSaysLessThanItSeems(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [cluster]\ntargets:\n  - { cluster: a }\nsource: { info: the inventory }\n---\n")
	s.write("ctx/apps/w.md", app("w", "placement: { targets: [{ where: { cluster: [a, gone] } }, { where: { cluster: [b] } }] }\n"))
	out := s.ok("how", "w", "runtime")
	for _, want := range []string{"may not be all of them", "where.cluster[1]", "placement.targets[1] matches no listed target"} {
		assertContains(t, out, want)
	}
}
