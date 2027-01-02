package repo_test

import (
	"reflect"
	"strings"
	"testing"

	"constellation/internal/store/repo"
)

// rejects expects the parse to fail and name the field.
func rejects(t *testing.T, err error, text, field string) {
	t.Helper()
	if err == nil || !strings.Contains(err.Error(), field) {
		t.Errorf("%q: err = %v, want one naming %q", text, err, field)
	}
}

func TestParseEnvironment(t *testing.T) {
	env, err := repo.ParseEnvironment("---\nlevels: [stability, k8s_cluster-2]\n" +
		"targets:\n  - { stability: prod, k8s_cluster-2: \"1.10\" }\n  - { stability: dev }\n" +
		"source: { info: inventory, auth: env:TOKEN }\n---\nHow it deploys.\n")
	if err != nil {
		t.Fatal(err)
	}
	want := []map[string]string{{"stability": "prod", "k8s_cluster-2": "1.10"}, {"stability": "dev"}}
	if !reflect.DeepEqual(env.Targets, want) || len(env.Levels) != 2 || env.Source == nil ||
		env.Source.Auth != "env:TOKEN" || !strings.Contains(env.Body, "How it deploys.") {
		t.Errorf("env = %+v", env)
	}
}

func TestParseEnvironmentErrors(t *testing.T) {
	for header, field := range map[string]string{
		"targets: []":                         "levels",
		"levels: []":                          "levels",
		"levels: cluster":                     "levels",
		"levels: [a, a]":                      "levels",
		"levels: [Cluster]":                   "levels",
		"levels: [1a]":                        "levels",
		"levels: [\"a b\"]":                   "levels",
		"levels: [window]":                    "levels",
		"levels: [a]\ntargets: { a: x }":      "targets",
		"levels: [a]\ntargets: [x]":           "targets[0]",
		"levels: [a]\ntargets: [{ a: 1.10 }]": "targets[0].a",
		"levels: [a]\ntargets: [{ a: true }]": "targets[0].a",
		"levels: [a]\ntargets: [{ a: }]":      "targets[0].a",
		"levels: [a]\ntargets: [{ a: \"\" }]": "targets[0].a",
		"levels: [a]\ntargets: [{ a: [x] }]":  "targets[0].a",
		"levels: [a]\nsource: somewhere":      "source",
	} {
		_, err := repo.ParseEnvironment("---\n" + header + "\n---\n")
		rejects(t, err, header, field)
	}
	_, err := repo.ParseEnvironment("levels: [a]\n")
	rejects(t, err, "no frontmatter", "frontmatter")
}

func TestParsePlacementErrors(t *testing.T) {
	for placement, field := range map[string]string{
		"prod":                                  "placement",
		"{}":                                    "placement",
		`{ none: x, targets: [{ where: {} }] }`: "placement",
		`{ none: x, lookup: { info: y } }`:      "placement",
		`{ lookup: {}, targets: [{ where: {} }] }`: "placement",
		`{ none: "" }`:                          "placement.none",
		`{ lookup: x }`:                         "placement.lookup",
		`{ targets: [] }`:                       "placement.targets",
		`{ targets: { where: {} } }`:            "placement.targets",
		`{ targets: [{ info: x }] }`:            "placement.targets[0].where",
		`{ targets: [{ where: prod }] }`:        "placement.targets[0].where",
		`{ targets: [{ where: { a: x } }] }`:    "placement.targets[0].where.a",
		`{ targets: [{ where: { a: [] } }] }`:   "placement.targets[0].where.a",
		`{ targets: [{ where: { a: [1] } }] }`:  "placement.targets[0].where.a",
		`{ targets: [{ where: { a: [""] } }] }`: "placement.targets[0].where.a",
	} {
		_, err := repo.ParseApp("apps/x.md", "---\nname: x\nplacement: "+placement+"\n---\n")
		rejects(t, err, placement, field)
	}
}
