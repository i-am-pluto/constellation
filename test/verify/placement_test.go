package verify_test

// `<level>` in a recorded command, filled in from the app's placement.

import (
	"encoding/json"
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"constellation/internal/model"
)

const environment = `---
levels: [stability, region, cluster]
targets:
  - { stability: prod, region: eu, cluster: p-eu }
  - { stability: prod, region: us, cluster: p-us }
  - { stability: dev, region: eu, cluster: d-eu }
  - { stability: dev, cluster: d-any }
---
`

const everywhere = "{ targets: [{ where: {} }] }"

// placedRepo is a context with this environment.md ("" for none) whose app `hub` has this placement
// ("" for none) and records the commands.
func placedRepo(t *testing.T, env, placement string, commands ...string) (dir string) {
	t.Helper()
	dir, _ = contextRepo(t)
	if env != "" {
		write(t, filepath.Join(dir, "environment.md"), env)
	}
	list, err := json.Marshal(commands)
	if err != nil {
		t.Fatal(err)
	}
	if placement != "" {
		placement = "placement: " + placement + "\n"
	}
	write(t, filepath.Join(dir, "apps/hub.md"), "---\nname: hub\n"+placement+"connections:\n"+
		"  - { role: logs, connector: c, read_only_commands: "+string(list)+" }\n---\n")
	return dir
}

// targetsOf is an environment with one level, `cluster`, and one target per value.
func targetsOf(values ...string) string {
	var out strings.Builder
	out.WriteString("---\nlevels: [cluster]\ntargets:\n")
	for _, v := range values {
		quoted, _ := json.Marshal(v)
		out.WriteString("  - { cluster: " + string(quoted) + " }\n")
	}
	return out.String() + "---\n"
}

func texts(commands []model.VerifyCommand) []string {
	out := make([]string, len(commands))
	for i, c := range commands {
		out[i] = c.Command
	}
	return out
}

// notRunnable expects the one entry, as written, with a reason that says why.
func notRunnable(t *testing.T, dir, template, why string) {
	t.Helper()
	got := list(t, dir, "hub")
	if len(got) != 1 || got[0].Command != template || got[0].Runnable || got[0].Run != "" ||
		got[0].Template != "" || !strings.Contains(got[0].Why, why) {
		t.Errorf("%q: got %+v, want it once as written, not runnable because %q", template, got, why)
	}
}

func TestExpansionNotRunnable(t *testing.T) {
	const command = "echo <cluster>"
	for name, c := range map[string]struct{ env, placement, command, why string }{
		"no placement":            {environment, "", command, "no placement"},
		"looked up":               {environment, "{ lookup: { info: ask } }", command, "looked up"},
		"none":                    {environment, "{ none: laptop }", command, "none"},
		"no matching target":      {environment, "{ targets: [{ where: { cluster: [nope] } }] }", command, "no listed target matches"},
		"no listed targets":       {"---\nlevels: [cluster]\n---\n", everywhere, command, "no listed target matches"},
		"target lacks a level":    {environment, everywhere, "echo <region>", "targets[3] has no region"},
		"program word":            {environment, everywhere, "<cluster> get", "program"},
		"part of program word":    {environment, everywhere, "kubectl-<cluster> get", "program"},
		"after a dash":            {environment, everywhere, "echo -<cluster>", "flag"},
		"after two dashes":        {environment, everywhere, "echo --<cluster>=1", "flag"},
		"after dashes in quotes":  {environment, everywhere, `echo "--<cluster>"`, "flag"},
		"second level after dash": {environment, "{ targets: [{ where: { region: [eu] } }] }", "echo <cluster> -<region>", "flag"},
	} {
		t.Run(name, func(t *testing.T) {
			dir := placedRepo(t, c.env, c.placement, c.command)
			notRunnable(t, dir, c.command, c.why)
			_, err := find(t, dir, "hub", c.command)
			refused(t, err, model.CodeConflict)
		})
	}
}

// A value is put into a command only when it cannot add an argument, a flag or break quoting.
func TestExpansionRefusesUnsafeValues(t *testing.T) {
	for _, value := range []string{
		"a b", "a;b", "-rf", ".hidden", "_x", "a'b", `a"b`, "$(id)", "a/../b", "a=b", "a\nb", "a*", "é",
	} {
		t.Run(fmt.Sprintf("%q", value), func(t *testing.T) {
			// One safe target does not save the entry.
			dir := placedRepo(t, targetsOf("safe", value), everywhere, `echo "<cluster>"`)
			notRunnable(t, dir, `echo "<cluster>"`, "cannot be put in a command")
		})
	}
	dir := placedRepo(t, targetsOf("A", "0", "a.b_c-1"), everywhere, "echo <cluster>")
	if got := texts(list(t, dir, "hub")); !slices.Equal(got, []string{"echo A", "echo 0", "echo a.b_c-1"}) {
		t.Errorf("safe values: %q", got)
	}
}

func TestExpandedTextPassesTheUsualChecks(t *testing.T) {
	token := "ghp_" + strings.Repeat("a1B2", 9)
	dir := placedRepo(t, targetsOf(token), everywhere, "echo <cluster>")
	got := list(t, dir, "hub")
	if len(got) != 1 || got[0].Runnable || strings.Contains(got[0].Command+got[0].Run+got[0].Why, token) {
		t.Errorf("got %+v", got)
	}
}

func TestWhereSelectsTargets(t *testing.T) {
	const command = "echo <cluster>"
	for name, c := range map[string]struct {
		placement string
		want      []string // nil: matches nothing
	}{
		"empty is every target": {everywhere, []string{"p-eu", "p-us", "d-eu", "d-any"}},
		"values are OR":         {"{ targets: [{ where: { cluster: [d-eu, p-eu] } }] }", []string{"p-eu", "d-eu"}},
		"levels are AND":        {"{ targets: [{ where: { stability: [prod], region: [eu] } }] }", []string{"p-eu"}},
		"entries add up once": {"{ targets: [{ where: { stability: [prod] } }, { where: { region: [eu] } }] }",
			[]string{"p-eu", "p-us", "d-eu"}},
		"target without the level":  {"{ targets: [{ where: { region: [eu, us] } }] }", []string{"p-eu", "p-us", "d-eu"}},
		"undeclared level":          {"{ targets: [{ where: { zone: [a] } }] }", nil},
		"typo beside a good level":  {"{ targets: [{ where: { stability: [prod], regoin: [eu] } }] }", nil},
		"value no target has":       {"{ targets: [{ where: { stability: [Prod] } }] }", nil},
		"bad entry widens no other": {"{ targets: [{ where: { zone: [a] } }, { where: { region: [us] } }] }", []string{"p-us"}},
		"no combination of the two": {"{ targets: [{ where: { stability: [dev], region: [us] } }] }", nil},
	} {
		t.Run(name, func(t *testing.T) {
			dir := placedRepo(t, environment, c.placement, command)
			if c.want == nil {
				notRunnable(t, dir, command, "no listed target matches")
				return
			}
			want := make([]string, len(c.want))
			for i, v := range c.want {
				want[i] = "echo " + v
			}
			if got := texts(list(t, dir, "hub")); !slices.Equal(got, want) {
				t.Errorf("got %q, want %q", got, want)
			}
		})
	}
}

// A key a target has that is no level selects nothing either.
func TestWhereOnAnUndeclaredKeyOfATargetMatchesNothing(t *testing.T) {
	dir := placedRepo(t, "---\nlevels: [cluster]\ntargets:\n  - { cluster: c1, zone: a }\n---\n",
		"{ targets: [{ where: { zone: [a] } }] }", "echo <cluster>")
	notRunnable(t, dir, "echo <cluster>", "no listed target matches")
}

// A target that is not selected may lack a level the command uses.
func TestUnselectedTargetMayLackALevel(t *testing.T) {
	dir := placedRepo(t, environment, "{ targets: [{ where: { region: [eu] } }] }", "echo <region>-<cluster>")
	if got := texts(list(t, dir, "hub")); !slices.Equal(got, []string{"echo eu-p-eu", "echo eu-d-eu"}) {
		t.Errorf("got %q", got)
	}
}

func TestExpandsOncePerDistinctCombination(t *testing.T) {
	dir := placedRepo(t, environment, everywhere,
		"echo <stability>", "echo <stability>/<stability>", "echo plain")
	got := list(t, dir, "hub")
	want := []string{"echo prod", "echo dev", "echo prod/prod", "echo dev/dev", "echo plain"}
	if !slices.Equal(texts(got), want) {
		t.Fatalf("got %q, want %q", texts(got), want)
	}
	if got[0].Template != "echo <stability>" || got[0].Role != "logs" || !got[0].Runnable ||
		got[0].Run != "cstl verify run 'hub' 'echo prod'" || got[4].Template != "" {
		t.Errorf("entries: %+v", got)
	}
}

func TestExpansionCap(t *testing.T) {
	values := func(n int) []string {
		out := make([]string, n)
		for i := range out {
			out[i] = fmt.Sprintf("c%d", i)
		}
		return out
	}
	dir := placedRepo(t, targetsOf(values(200)...), everywhere, "echo <cluster>")
	if got := list(t, dir, "hub"); len(got) != 200 || !got[0].Runnable || !got[199].Runnable {
		t.Errorf("200: %d entries %+v", len(got), got[:1])
	}
	dir = placedRepo(t, targetsOf(values(201)...), everywhere, "echo <cluster>")
	notRunnable(t, dir, "echo <cluster>", "more than 200")

	// The cap counts commands, not targets.
	var env strings.Builder
	env.WriteString("---\nlevels: [stability, cluster]\ntargets:\n")
	for i := range 120 {
		fmt.Fprintf(&env, "  - { stability: s%d, cluster: c%d }\n", i%3, i)
	}
	dir = placedRepo(t, env.String()+"---\n", everywhere, "echo <stability>")
	if got := texts(list(t, dir, "hub")); !slices.Equal(got, []string{"echo s0", "echo s1", "echo s2"}) {
		t.Errorf("got %q", got)
	}
}

func TestVerifyRunTakesOnlyTheExpandedText(t *testing.T) {
	dir := placedRepo(t, environment, "{ targets: [{ where: { stability: [prod] } }] }", "echo <cluster>")
	for _, command := range []string{"echo <cluster>", "echo d-eu", "echo p-eu ", "echo  p-eu", "echo 'p-eu'"} {
		_, err := find(t, dir, "hub", command)
		refused(t, err, model.CodeNotFound)
	}
	if out := run(t, dir, "echo p-us", time.Minute); !out.OK || out.Output != "p-us\n" || out.Command != "echo p-us" {
		t.Errorf("run = %+v", out)
	}
}

func TestBracesAreLiteral(t *testing.T) {
	command := `echo '{{.State}}' '{cluster}' '{<cluster>}'`
	dir := placedRepo(t, targetsOf("c1"), everywhere, command)
	want := `echo '{{.State}}' '{cluster}' '{c1}'`
	if out := run(t, dir, want, time.Minute); out.Output != "{{.State}} {cluster} {c1}\n" {
		t.Errorf("output = %q", out.Output)
	}
}

// An app with no placement, and no environment to declare levels, means the text literally.
func TestWithoutEnvironmentTextIsLiteral(t *testing.T) {
	dir := placedRepo(t, "", "", "echo '<cluster>'")
	got := list(t, dir, "hub")
	if len(got) != 1 || !got[0].Runnable || got[0].Command != "echo '<cluster>'" || got[0].Template != "" {
		t.Errorf("got %+v", got)
	}
}

func TestBrokenEnvironment(t *testing.T) {
	dir := placedRepo(t, "---\nlevels: [\n---\n", everywhere, "echo '<cluster>'", "echo plain", "echo '<window>'")
	got := list(t, dir, "hub")
	if len(got) != 3 {
		t.Fatalf("got %+v", got)
	}
	if got[0].Runnable || !strings.Contains(got[0].Why, "environment.md cannot be read") {
		t.Errorf("placeholder: %+v", got[0])
	}
	if !got[1].Runnable || !got[2].Runnable {
		t.Errorf("commands without a level: %+v", got[1:])
	}
	_, err := find(t, dir, "hub", "echo '<cluster>'")
	refused(t, err, model.CodeConflict)
}

func TestLookupCommandsAreListedAndNotExpanded(t *testing.T) {
	dir := placedRepo(t, environment,
		`{ lookup: { info: ask, read_only_commands: ["echo where", "echo '{cluster}'"] } }`, "echo <cluster>")
	got := list(t, dir, "hub")
	if len(got) != 3 {
		t.Fatalf("got %+v", got)
	}
	for i, command := range []string{"echo where", "echo '{cluster}'"} {
		c := got[i+1]
		if c.Command != command || c.For != "placement" || c.Role != "" || c.Template != "" || !c.Runnable {
			t.Errorf("lookup %d: %+v", i, c)
		}
	}
	if got[0].For != "" {
		t.Errorf("connection command: %+v", got[0])
	}
	if out := run(t, dir, "echo where", time.Minute); out.Output != "where\n" {
		t.Errorf("run = %+v", out)
	}
}

func TestLinkCommandsExpandWithTheRecordingAppsPlacement(t *testing.T) {
	dir := placedRepo(t, environment, "{ targets: [{ where: { cluster: [p-eu] } }] }", "echo <cluster>")
	write(t, filepath.Join(dir, "apps/other.md"), "---\nname: other\n"+
		"placement: { targets: [{ where: { cluster: [d-eu] } }] }\nlinks:\n"+
		"  - { to: hub, read_only_commands: [\"echo to <cluster>\"] }\n---\n")
	got := list(t, dir, "other")
	if len(got) != 1 || got[0].Command != "echo to d-eu" || got[0].To != "hub" || got[0].Template != "echo to <cluster>" {
		t.Errorf("got %+v", got)
	}
}

// What a wrapper runs, what follows dashes once quotes are gone and what follows `$` is not a plain argument.
func TestExpansionDoesNotChooseMoreThanAnArgument(t *testing.T) {
	env := "---\nlevels: [cell, cluster]\ntargets:\n  - { cell: x, cluster: sh }\n---\n"
	for command, why := range map[string]string{
		`find /d -d<cell>`:                          "would choose a flag",
		`find /d {-<cell>,-print}`:                  "an unquoted brace",
		`. <cluster>`:                               "starts with the program it runs",
		"AWS_PROFILE=x <cluster> get":               "starts with the program it runs",
		"env <cluster>":                             "starts with the program it runs",
		"timeout 5 <cluster>":                       "starts with the program it runs",
		"env -u HOME <cluster>":                     "starts with the program it runs",
		"timeout -s KILL 5 <cluster>":               "starts with the program it runs",
		`KUBECTL_OPTS="-n shop" <cluster> get pods`: "starts with the program it runs",
		"<cluster> status":                          "starts with the program it runs",
		"/usr/bin/env <cluster>":                    "starts with the program it runs",
		`find /d -"<cell>"`:                         "would choose a flag",
		`find /d \-<cell>`:                          "a backslash",
		`echo "$<cell>"`:                            "a $ other than",
		"echo ${<cell>}":                            "a $ other than",
		"echo $AWS_<cell>":                          "a $ other than",
	} {
		t.Run(command, func(t *testing.T) {
			dir := placedRepo(t, env, everywhere, command)
			notRunnable(t, dir, command, why)
			_, err := find(t, dir, "hub", command)
			refused(t, err, model.CodeConflict)
		})
	}
}

func TestUnfilledPlaceholderIsNotRunAsText(t *testing.T) {
	for name, c := range map[string]struct{ env, command, why string }{
		"misspelled level": {environment, `echo "<clutser>"`, "<clutser> is not a level"},
		"no environment":   {"", `echo "<cluster>"`, "there is no environment.md"},
	} {
		t.Run(name, func(t *testing.T) {
			dir := placedRepo(t, c.env, everywhere, c.command)
			notRunnable(t, dir, c.command, c.why)
			_, err := find(t, dir, "hub", c.command)
			refused(t, err, model.CodeConflict)
		})
	}

	command := `echo "<cluster>"`
	dir := placedRepo(t, environment, `{ lookup: { read_only_commands: ['`+command+`'] } }`)
	got := list(t, dir, "hub")
	if len(got) != 1 || got[0].Command != command || got[0].For != "placement" || got[0].Runnable || got[0].Why == "" {
		t.Errorf("lookup: %+v", got)
	}
	_, err := find(t, dir, "hub", command)
	refused(t, err, model.CodeConflict)

	// An app with no placement does not mean `<title>` as a placeholder.
	dir = placedRepo(t, environment, "", `echo "<title>"`)
	if out := run(t, dir, `echo "<title>"`, time.Minute); out.Output != "<title>\n" {
		t.Errorf("run = %+v", out)
	}
}
