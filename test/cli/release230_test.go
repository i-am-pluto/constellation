package cli_test

// What 2.3.0 adds to placement: `except`, a connection's `where`, what backs a placement, `$NAME` in
// templated commands, `verify <app> <role|app>`, `apps --on` and the outdated note of a scheduled run.

import (
	"fmt"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
)

// regions has a prod target without a region, and a dev one outside the prod placement.
const regions = `---
levels: [stability, cluster, region]
targets:
  - { stability: prod, cluster: p1, region: eu }
  - { stability: prod, cluster: p2, region: us }
  - { stability: prod, cluster: p3 }
  - { stability: dev, cluster: d1, region: eu }
---
`

// regionApps is a graph of these apps beside regions.
func regionApps(t *testing.T, apps map[string]string) *sandbox {
	t.Helper()
	s := graphOf(t, "{}\n", apps)
	s.write("ctx/environment.md", regions)
	return s
}

// logs is a connections block of one logs role with these commands; more goes inside the entry.
func logs(more string, commands ...string) string {
	var out strings.Builder
	out.WriteString("connections:\n  - role: logs\n    connector: c\n" + more + "    read_only_commands:\n")
	for _, command := range commands {
		fmt.Fprintf(&out, "      - %q\n", command)
	}
	return out.String()
}

const everywhere = "placement: { targets: [{ where: {} }] }\n"

// runnable is what `verify` would run, and refused is the reasons of what it would not.
func runnable(s *sandbox, args ...string) (run, refused []string) {
	s.t.Helper()
	for _, c := range decode[model.VerifyList](s, append([]string{"verify"}, args...)...).Commands {
		if c.Runnable {
			run = append(run, c.Command)
		} else {
			refused = append(refused, c.Why)
		}
	}
	return run, refused
}

func TestExceptLeavesOutItsValuesAndTargetsWithoutTheLevel(t *testing.T) {
	s := regionApps(t, map[string]string{
		"a": "placement: { targets: [{ where: { stability: [prod] }, except: { region: [us] } }] }\n" + logs("", "echo <cluster>"),
	})
	// p2 has the value; p3 has no region, and a gap must not widen.
	if run, _ := runnable(s, "a"); !slices.Equal(run, []string{"echo p1"}) {
		t.Errorf("verify = %q", run)
	}
	how := decode[model.How](s, "how", "a", "runtime")
	entry := how.Placement.Targets[0]
	if len(entry.Matched) != 1 || entry.Matched[0]["cluster"] != "p1" || !slices.Equal(entry.Except["region"], []string{"us"}) {
		t.Errorf("placement = %+v", entry)
	}
}

func TestExceptOfAnUndeclaredLevelSelectsNothing(t *testing.T) {
	s := regionApps(t, map[string]string{
		"a": "placement: { targets: [{ where: {}, except: { zone: [z] } }] }\n" + logs("", "echo <cluster>"),
	})
	s.write("ctx/environment.md", "---\nlevels: [cluster]\ntargets:\n  - { cluster: p1, zone: q }\n---\n")
	run, refused := runnable(s, "a")
	if len(run) != 0 || len(refused) != 1 || !strings.Contains(refused[0], "no listed target") {
		t.Errorf("verify = %q, %q", run, refused)
	}
	s.checkReports(`"code":"unknown_level","file":"apps/a.md","message":"placement\.targets\[0\]\.except\.zone: `)
}

func TestCheckAndHowReportAnExceptThatSaysLessThanItSeems(t *testing.T) {
	s := regionApps(t, map[string]string{
		"typo": "placement: { targets: [{ where: {}, except: { region: [gone] } }] }\n",
		"all":  "placement: { targets: [{ where: { cluster: [p1] }, except: { region: [eu] } }] }\n",
	})
	s.checkReports(
		`"code":"unmatched_target","file":"apps/typo.md","message":"placement\.targets\[0\]\.except\.region\[0\]: `,
		`"code":"unmatched_target","file":"apps/all.md","message":"placement\.targets\[0\]\.where: `)
	assertContains(t, s.ok("how", "typo", "runtime"), "placement.targets[0].except.region[0]")
}

func TestCheckRefusesAnEmptyExceptList(t *testing.T) {
	s := regionApps(t, map[string]string{"a": "placement: { targets: [{ where: {}, except: { region: [] } }] }\n"})
	s.checkReports(`apps/a\.md`, `except\.region: needs at least one value`)
}

func TestConnectionWhereNarrowsAndNeverWidensThePlacement(t *testing.T) {
	s := regionApps(t, map[string]string{
		"a": "placement: { targets: [{ where: { stability: [prod] } }] }\n" +
			logs("    where: { cluster: [p2, d1] }\n", "echo <cluster>", "echo plain"),
	})
	if run, _ := runnable(s, "a"); !slices.Equal(run, []string{"echo p2", "echo plain"}) {
		t.Errorf("verify = %q", run)
	}
	s.fails("records no such command", "verify", "run", "a", "echo p1")
	s.fails("records no such command", "verify", "run", "a", "echo d1")
	if ran := decode[model.VerifyRun](s, "verify", "run", "a", "echo p2"); ran.Output != "p2\n" {
		t.Errorf("run = %+v", ran)
	}
	how := decode[model.How](s, "how", "a", "logs")
	if len(how.Connections) != 1 || !slices.Equal(how.Connections[0].Where["cluster"], []string{"p2", "d1"}) {
		t.Errorf("how = %+v", how.Connections)
	}
	assertContains(t, s.ok("app", "a"), `"where":{"cluster":["p2","d1"]}`)
}

func TestLoopNarrowsByTheWhereOfTheRecordingConnection(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", regions)
	s.write("ctx/apps/front.md", app("front", "placement: { targets: [{ where: { stability: [prod] } }] }\n"+
		"links: [{ to: db }]\n"+logs("    where: { cluster: [p1] }\n", "echo own <cluster>")))
	s.write("ctx/apps/db.md", app("db", everywhere+
		"connections:\n  - { role: runtime, connector: c, where: { stability: [dev] }, read_only_commands: [\"echo db <cluster>\"] }\n"))
	if plan := dryRun(s, "front"); !slices.Equal(plan.Allow, []string{"echo own p1", "echo db d1"}) || len(plan.Skipped) != 0 {
		t.Errorf("plan = %+v", plan)
	}
}

func TestCheckConnectionWhere(t *testing.T) {
	const prod = "placement: { targets: [{ where: { stability: [prod] } }] }\n"
	for name, c := range map[string]struct {
		file  string
		wants []string
	}{
		"undeclared level": {prod + logs("    where: { zone: [a] }\n"),
			[]string{`"code":"unknown_level"`, `connections\[0\]\.where\.zone`}},
		"value no target has": {prod + logs("    where: { cluster: [p9] }\n"),
			[]string{`"code":"unmatched_target"`, `connections\[0\]\.where\.cluster\[0\]`}},
		"no listed placement": {logs("    where: { cluster: [p1] }\n"),
			[]string{`"code":"unmatched_target"`, `connections\[0\]\.where: narrows nothing`}},
		"nothing in the placement": {prod + logs("    where: { cluster: [d1] }\n", "echo <cluster>"),
			[]string{`"code":"unfillable_command"`, `connections\[0\]\.read_only_commands\[0\]: no listed target`}},
		"not a list": {prod + logs("    where: { cluster: p1 }\n"), []string{`apps/x\.md`, `connections\[0\]\.where\.cluster`}},
	} {
		t.Run(name, func(t *testing.T) {
			regionApps(t, map[string]string{"x": c.file}).checkReports(c.wants...)
		})
	}
}

// evidenced is an app with a listed placement citing line `line` of a file in the repo `orders`.
func evidenced(t *testing.T, line int) *sandbox {
	t.Helper()
	s := citing(t, "placement:\n  by: agent\n  checked: 2027-01-01\n"+
		fmt.Sprintf("  evidence: [{ repo: orders, path: deploy.yml, line: %d, text: \"cluster: p1\" }]\n", line)+
		"  targets: [{ where: {} }]\n", map[string]string{"deploy.yml": "app: x\ncluster: p1\n"})
	s.write("ctx/environment.md", regions)
	return s
}

func TestPlacementCarriesWhatBacksIt(t *testing.T) {
	s := evidenced(t, 2)
	s.passes()
	p := decode[model.How](s, "how", "x", "runtime").Placement
	if p.By != "agent" || p.Checked != "2027-01-01" || len(p.Evidence) != 1 || p.Evidence[0].Path != "deploy.yml" {
		t.Errorf("placement = %+v", p)
	}
}

func TestCheckReportsMovedPlacementEvidence(t *testing.T) {
	evidenced(t, 1).checkReports(`"code":"stale_evidence","file":"apps/x.md","message":"placement\.evidence\[0\]: [^"]*moved to line 2`)
}

// The evidence names a repo by key: the answer has to say where that repo is, as for a claim.
func TestPlacementEvidenceNamesTheDirectoryOfItsRepo(t *testing.T) {
	s := citing(t, "placement:\n  evidence: [{ repo: away, path: deploy.yml }]\n  targets: [{ where: {} }]\n", nil)
	s.mkdir("nowhere")
	for _, args := range [][]string{{"how", "x", "runtime"}, {"app", "x"}} {
		got := decode[struct {
			Repos map[string]string `json:"repos"`
		}](s, args...)
		if got.Repos["away"] != s.abs("nowhere") {
			t.Errorf("%v: repos = %v", args, got.Repos)
		}
	}
}

func TestCheckPlacementOrigin(t *testing.T) {
	for name, c := range map[string]struct{ more, want string }{
		"checked is a date": {"checked: yesterday", `placement\.checked: must `},
		"by is an author":   {"by: nobody", `placement\.by: `},
		"evidence key":      {"evidence: [{ repo: orders, path: a, lin: 1 }]", `placement\.evidence\[0\]\.lin`},
		// Only by, checked and evidence are kept, so anything else must not pass in silence.
		"status is not kept":     {"status: disputed", `"code":"unknown_key"[^}]*placement\.status`},
		"confidence is not kept": {"confidence: 0.1", `"code":"unknown_key"[^}]*placement\.confidence`},
	} {
		t.Run(name, func(t *testing.T) {
			s := regionApps(t, map[string]string{"x": "placement: { " + c.more + ", targets: [{ where: {} }] }\n"})
			s.checkReports(c.want)
		})
	}
}

func TestVariableBesideAPlaceholderIsLeftToTheShell(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [cluster]\ntargets:\n  - { cluster: p1 }\n---\n")
	s.write("ctx/apps/w.md", app("w", everywhere+logs("",
		`echo $HOME <cluster>`, `echo "$KUBECONFIG" <cluster>`, `echo --token=$TOKEN --context <cluster>`,
		`echo $A_1 <cluster>`, `echo <cluster> $TAIL`)))
	want := []string{`echo $HOME p1`, `echo "$KUBECONFIG" p1`, `echo --token=$TOKEN --context p1`, `echo $A_1 p1`, `echo p1 $TAIL`}
	if plan := dryRun(s, "w"); !slices.Equal(plan.Allow, want) || len(plan.Skipped) != 0 {
		t.Errorf("plan = %+v", plan)
	}
	// `verify` uses no shell, so it lists each filled in and does not run it.
	listed := decode[model.VerifyList](s, "verify", "w").Commands
	if len(listed) != len(want) {
		t.Fatalf("verify = %+v", listed)
	}
	for i, c := range listed {
		if c.Command != want[i] || c.Runnable || !strings.Contains(c.Why, "needs a shell") {
			t.Errorf("verify[%d] = %+v", i, c)
		}
	}
}

// refusedByLoop expects a loop to allow none of the commands, whatever the reason given.
func refusedByLoop(t *testing.T, commands ...string) {
	t.Helper()
	s := loopSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [cluster]\ntargets:\n  - { cluster: p1 }\n---\n")
	s.write("ctx/apps/w.md", app("w", everywhere+logs("", commands...)))
	plan := dryRun(s, "w")
	if len(plan.Allow) != 0 {
		t.Errorf("allow = %q", plan.Allow)
	}
	for _, command := range commands {
		skippedWhy(t, plan, command, "$")
	}
}

func TestLoopRefusesADollarThatAValueCouldSteer(t *testing.T) {
	refusedByLoop(t,
		`echo $<cluster>`, `echo $AWS_<cluster>`, `echo $AWS<cluster>`, `echo "$AWS_"<cluster>`, `echo $AWS_''<cluster>`,
		`echo ${HOME} <cluster>`, `echo $(id) <cluster>`, `echo $'x' <cluster>`, `echo $1 <cluster>`, `echo $home <cluster>`)
}

// A shell reads `$AWS_x<cluster>` as the variable AWS_xp1: the value picks the variable.
func TestLoopRefusesAValueThatWouldEndAVariableName(t *testing.T) {
	refusedByLoop(t, `echo $AWS_x<cluster>`, `echo $Region<cluster>`)
}

func TestValuesThatMayBePutInACommand(t *testing.T) {
	accepted := []string{"arn:aws:eks:eu-west-1:123456789012:cluster/prod", "eu/west", "api.example:6443", "gke_p_europe-west1_c", "a./b"}
	refused := []string{"a..b", "a/../b", "..", "/etc/passwd", ":a", "-a", ".a", "a b", "a;b", "a$b", "a*b", "a'b", "a<b"}
	var env strings.Builder
	env.WriteString("---\nlevels: [cluster]\ntargets:\n")
	apps := map[string]string{}
	for i, value := range slices.Concat(accepted, refused) {
		fmt.Fprintf(&env, "  - { cluster: %q }\n", value)
		apps[fmt.Sprintf("v%d", i)] = fmt.Sprintf("placement: { targets: [{ where: { cluster: [%q] } }] }\n", value) + logs("", "echo <cluster>")
	}
	s := graphOf(t, "{}\n", apps)
	s.write("ctx/environment.md", env.String()+"---\n")
	for i, value := range slices.Concat(accepted, refused) {
		run, why := runnable(s, fmt.Sprintf("v%d", i))
		if i < len(accepted) {
			if !slices.Equal(run, []string{"echo " + value}) {
				t.Errorf("%q: run %q, refused %q", value, run, why)
			}
		} else if len(run) != 0 || len(why) != 1 || !strings.Contains(why[0], "cannot be put in a command") {
			t.Errorf("%q: run %q, refused %q", value, run, why)
		}
	}
}

func TestCheckReportsCommandsThatCannotBeFilledIn(t *testing.T) {
	s := regionApps(t, map[string]string{
		"noplace": logs("", "echo ok", "echo <cluster>"),
		"typo":    everywhere + "links: [{ to: noplace, read_only_commands: [\"echo <clustr>\"] }]\n",
		"asks":    "placement: { lookup: { info: ask, read_only_commands: [ls, \"echo <cluster>\"] } }\n",
		"gap":     everywhere + logs("", "echo <region>"),
		"good":    everywhere + logs("", "echo <cluster>", "echo <cluster> --since <window>"),
	})
	s.checkReports(
		`"code":"unfillable_command","file":"apps/noplace.md","message":"connections\[0\]\.read_only_commands\[1\]: [^"]*no placement`,
		`"code":"unfillable_command","file":"apps/typo.md","message":"links\[0\]\.read_only_commands\[0\]: [^"]*not a level`,
		`"code":"unfillable_command","file":"apps/asks.md","message":"placement\.lookup\.read_only_commands\[1\]: `,
		`"code":"unfillable_command","file":"apps/gap.md","message":"connections\[0\]\.read_only_commands\[0\]: [^"]*has no region`)
	if out := s.run("check").stdout; strings.Count(out, `"code":"unfillable_command"`) != 4 || strings.Contains(out, "apps/good.md") {
		t.Errorf("check = %s", out)
	}
}

func TestVerifyOfOneRoleOrLinkedApp(t *testing.T) {
	s := regionApps(t, map[string]string{
		"a": "placement: { lookup: { info: ask, read_only_commands: [echo lookup] } }\n" +
			"links: [{ to: db, read_only_commands: [echo link] }]\n" +
			"connections:\n  - { role: logs, connector: c, read_only_commands: [echo logs] }\n" +
			"  - { role: metrics, connector: c, read_only_commands: [echo metrics] }\n",
		"db": "",
	})
	for only, want := range map[string][]string{
		"": {"echo logs", "echo metrics", "echo link", "echo lookup"}, "logs": {"echo logs"}, "db": {"echo link"},
		"cost": nil, "placement": nil,
	} {
		args := []string{"a"}
		if only != "" {
			args = append(args, only)
		}
		if run, refused := runnable(s, args...); !slices.Equal(run, want) || len(refused) != 0 {
			t.Errorf("verify %v = %q, %q; want %q", args, run, refused, want)
		}
	}
	// The filter only narrows the list: every record can still be run.
	s.ok("verify", "run", "a", "echo metrics")
	s.fails("wrong number of arguments", "verify", "a", "logs", "metrics")
}

func TestAppsOn(t *testing.T) {
	s := regionApps(t, map[string]string{
		"one":      "placement: { targets: [{ where: { cluster: [p1] } }] }\n",
		"excepted": "placement: { targets: [{ where: {}, except: { region: [us] } }] }\n",
		"asks":     "placement: { lookup: { info: ask } }\n",
		"bare":     "",
		"off":      "placement: { none: laptop }\n",
	})
	for on, want := range map[string][]string{
		"cluster=p1": {"excepted", "one"}, "cluster=p2": nil, "cluster=p3": nil,
		"stability=dev": {"excepted"}, "cluster=nowhere": nil,
	} {
		list := decode[model.AppList](s, "apps", "--on", on)
		var names []string
		for _, a := range list.Apps {
			names = append(names, a.Name)
		}
		slices.Sort(names)
		if !slices.Equal(names, want) {
			t.Errorf("--on %s = %q, want %q", on, names, want)
		}
		i := slices.IndexFunc(list.Warnings, func(w string) bool { return strings.HasPrefix(w, "not told") })
		if i < 0 || !strings.HasSuffix(list.Warnings[i], ": asks, bare") {
			t.Errorf("--on %s warnings = %q", on, list.Warnings)
		}
	}
	// No match is an empty list, not a missing one.
	assertContains(t, s.ok("apps", "--on", "cluster=nowhere"), `"apps":[]`)
	// Listed targets beside a source may not be all of them.
	s.write("ctx/environment.md", strings.Replace(regions, "---\n", "---\nsource: { info: inventory }\n", 1))
	assertContains(t, s.ok("apps", "--on", "cluster=p1"), "may not be all of them")
}

func TestAppsOnMistakes(t *testing.T) {
	s := regionApps(t, map[string]string{"a": everywhere})
	s.failsAll([]mistake{
		{`level=value`, []string{"apps", "--on", "cluster"}},
		{`level=value`, []string{"apps", "--on", "=p1"}},
		{`level=value`, []string{"apps", "--on", "cluster="}},
		{`"zone" is not a level; they are stability, cluster, region`, []string{"apps", "--on", "zone=p1"}},
	})
	s.write("ctx/environment.md", "broken\n")
	s.fails("cannot be read", "apps", "--on", "cluster=p1")
	s.write("ctx/environment.md", "---\nlevels: [cluster]\n---\n")
	assertContains(t, s.ok("apps", "--on", "cluster=p1"), `"apps":[]`)
	empty := newSandbox(t)
	empty.fails("no environment.md", "apps", "--on", "cluster=p1")
}

func TestMermaidShowsThreeValuesOfALevel(t *testing.T) {
	s := regionApps(t, map[string]string{
		"many":  "placement: { targets: [{ where: { cluster: [c1, c2, c3, c4, c5] }, except: { region: [r1, r2, r3, r4] } }] }\n",
		"three": "placement: { targets: [{ where: { cluster: [t1, t2, t3] } }] }\n",
	})
	drawn := s.ok("graph", "show", "--format", "mermaid")
	assertContains(t, drawn, "runs on: cluster: c1, c2, c3, +2 more, region: not r1, r2, r3, +1 more<br/>", "cluster: t1, t2, t3<br/>not recorded")
	if strings.Contains(drawn, "c4") || strings.Contains(drawn, "r4") {
		t.Errorf("drawn = %s", drawn)
	}
	// The data keeps every value.
	assertContains(t, s.ok("graph", "show"), `"c4","c5"`)
}

func TestScheduledRunSaysWhenItIsOutdated(t *testing.T) {
	const note = "schedule it again"
	s := loopSandbox(t)
	s.ok("loop", "schedule", "health", "--app", "shop", "--notify", `cat >"$HOME/notified"`)
	run := func() (report, notified string) {
		result := decode[model.LoopRun](s, "loop", "run", "health", "--app", "shop", "--scheduled")
		return s.absText(result.Report), s.read("notified")
	}
	if report, notified := run(); strings.Contains(report, note) || strings.Contains(notified, note) {
		t.Errorf("current schedule: %s", report)
	}

	file := "ctx/apps/shop.md"
	s.write(file, strings.Replace(s.read(file), "--since <window>", "--tail 10", 1))
	report, notified := run()
	// The verdict stays the first line, and what is sent out carries the note.
	if !strings.HasPrefix(report, "**shop: GREEN** | ok\n") || !strings.Contains(report, note) || !strings.Contains(notified, note) {
		t.Errorf("report:\n%s\nnotified:\n%s", report, notified)
	}
	// It still runs what was scheduled.
	if args := s.read("args"); !strings.Contains(args, "Bash("+window+")") || strings.Contains(args, "--tail") {
		t.Errorf("args:\n%s", args)
	}

	// A report of one line, and a failed run, say so too.
	s.fake("claude", `echo '**shop: GREEN** | short'`)
	if report, _ = run(); !strings.Contains(report, note) {
		t.Errorf("one line report:\n%s", report)
	}
	s.fake("claude", `exit 1`)
	s.fails("claude failed", "loop", "run", "health", "--app", "shop", "--scheduled")
	assertContains(t, s.read("notified"), "UNKNOWN", note)

	s.fake("claude", `echo '**shop: GREEN** | short'`)
	s.ok("loop", "schedule", "health", "--app", "shop", "--notify", `cat >"$HOME/notified"`)
	if report, _ = run(); strings.Contains(report, note) {
		t.Errorf("rescheduled:\n%s", report)
	}
}

// An app with none of the new keys is read as before, whether or not the team writes environment.md.
func TestAppWithoutTheNewKeysBehavesAsBefore(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/apps/old.md", app("old", logs("", "echo <container>", "echo <cluster>", "echo $HOME", "echo {a}", "echo plain")))
	answers := func() []string {
		plan := dryRun(s, "old")
		return []string{s.ok("verify", "old"), s.ok("how", "old", "logs"), s.ok("app", "old"),
			strings.Join(plan.Allow, "\n"), fmt.Sprint(plan.Skipped)}
	}
	before := answers()
	if run, refused := runnable(s, "old"); !slices.Equal(run, []string{"echo plain"}) || len(refused) != 4 {
		t.Errorf("verify = %q, %q", run, refused)
	}
	if plan := dryRun(s, "old"); !slices.Equal(plan.Allow, []string{"echo $HOME", "echo {a}", "echo plain"}) {
		t.Errorf("allow = %q", plan.Allow)
	}
	if out := s.run("check").stdout; strings.Contains(out, "apps/old.md") {
		t.Errorf("check = %s", out)
	}
	s.write("ctx/environment.md", regions)
	// `<cluster>` now names a level, which an app without a placement cannot fill.
	if _, refused := runnable(s, "old"); !slices.ContainsFunc(refused, func(why string) bool { return strings.Contains(why, "no placement") }) {
		t.Errorf("with an environment: %q", refused)
	}
	s.write("ctx/environment.md", "---\nlevels: [zone]\n---\n")
	if after := answers(); !slices.Equal(after, before) {
		t.Errorf("before %q\nafter %q", before, after)
	}
}

func TestLoopNarrowsByWhereForAConnectorThatNamesAnApp(t *testing.T) {
	s := loopSandbox(t)
	s.write("ctx/environment.md", "---\nlevels: [stability]\ntargets:\n  - { stability: dev }\n  - { stability: prod }\n---\n")
	s.write("ctx/workspace.yml", "team: t\nconnectors:\n  pulse: { app: pulse }\n")
	s.write("ctx/apps/pulse.md", app("pulse", ""))
	s.write("ctx/apps/w.md", app("w", "placement: { targets: [{ where: {} }] }\nconnections:\n"+
		"  - { role: runtime, connector: pulse, where: { stability: [dev] }, read_only_commands: [\"echo <stability>\"] }\n"))
	if plan := dryRun(s, "w"); !slices.Equal(plan.Allow, []string{"echo dev"}) {
		t.Errorf("allow = %q", plan.Allow)
	}
}
