package query_test

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"constellation/internal/model"
	. "constellation/internal/service/query"
)

func how(t *testing.T, x *Index, app, target string) *model.How {
	t.Helper()
	return answered[*model.How](t)(x.How(app, target))
}

func TestHowMergesEdgeAndConnectorSkillsEdgeFirstAndOnce(t *testing.T) {
	x := setup(t, files{"+workspace.yml": "connectors:\n  opensearch:\n    account: logs.example\n" +
		"    legacy: [x]\n    skills:\n      - { do: query, skill: opensearch-errors, when: generic }\n" +
		"      - { do: query, skill: opensearch-basics, when: any query }\n"})
	match := how(t, x, "orders", "LOGS").Connections[0]
	want(t, match.ConnectorInfo, map[string]any{"account": "logs.example"})
	var got [][3]string
	for _, s := range match.Skills {
		got = append(got, [3]string{s.Skill, s.ListedOn, s.When})
	}
	want(t, got, [][3]string{
		{"opensearch-errors", "app", "searching orders errors"},
		{"opensearch-basics", "connector", "any query"},
	})
	present, absent := match.Skills[0], match.Skills[1]
	if !strings.HasSuffix(present.Path, filepath.Join("skills", "opensearch-errors", "SKILL.md")) || !absent.Missing {
		t.Errorf("present = %+v, absent = %+v", present, absent)
	}
}

func TestHowReturnsEveryConnectionOfARole(t *testing.T) {
	x := setup(t, files{"apps/two.md": "---\nname: two\nconnections:\n  - { role: logs, connector: a }\n  - { role: logs, connector: b }\n---\n"})
	var uses []string
	for _, m := range how(t, x, "two", "logs").Connections {
		uses = append(uses, m.Connector)
	}
	want(t, uses, []string{"a", "b"})
}

func TestHowCrossesALinkByTheAliasOfItsTarget(t *testing.T) {
	x := setup(t, nil)
	match := how(t, x, "web-checkout", "order-service").Links[0]
	if match.To != "orders" {
		t.Errorf("match = %+v", match)
	}
	want(t, len(how(t, x, "orders", "payments").Links[0].Skills), 2)
}

func TestHowReturnsALinkFoundOnlyInCode(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x, codeLink("payments", "web-checkout", 3))
	match := how(t, x, "payments", "web-checkout").Links[0]
	if match.FoundIn != "code" || len(match.Skills) != 0 {
		t.Errorf("match = %+v", match)
	}
}

func TestHowWarnsAMissingLinkMayBeUndetectableOrUnreadable(t *testing.T) {
	x := setup(t, files{
		"apps/worker.md": "---\nname: worker\nrepo: orders\n---\n",
		"+workspace.yml": "connectors: { x: { skills: [{ do: q, skill: Bad, when: w }] } }\n",
	})
	notes := strings.Join(answered[*model.NoMatch](t)(x.How("worker", "orders")).Warnings, ";")
	for _, part := range []string{"same repo", "workspace.yml cannot be read"} {
		if !strings.Contains(notes, part) {
			t.Errorf("notes = %q, want %q", notes, part)
		}
	}
}

func TestHowMatchesATargetWithoutAnAppFileWhateverTheCase(t *testing.T) {
	x := setup(t, files{"apps/shop.md": "---\nname: shop\nconnections:\n  - { role: Stripe, connector: s }\nlinks:\n" +
		"  - to: Stripe\n    skills:\n      - { do: q, skill: s, when: first }\n      - { do: q, skill: s, when: second }\n---\n"})
	answer := how(t, x, "shop", "stripe")
	if len(answer.Connections) != 1 || len(answer.Links) != 1 {
		t.Fatalf("answer = %+v", answer)
	}
	var when []string
	for _, s := range answer.Links[0].Skills {
		when = append(when, s.When)
	}
	want(t, when, []string{"first", "second"})
}

func TestHowWithNoMatchSaysWhatTheAppHas(t *testing.T) {
	x := setup(t, nil)
	want(t, answered[*model.NoMatch](t)(x.How("orders", "metrics")), &model.NoMatch{Found: false, App: "orders", Asked: "metrics",
		Reason: "role_not_recorded", AppDir: filepath.Join(x.ContextDir, "../orders"), RecordIn: filepath.Join(x.ContextDir, "apps/orders.md"),
		RecordedRoles: []string{"logs", "docs"}, LinkedApps: []string{"payments"}})
	answered[*model.NotFound](t)(x.How("ordres", "logs"))
}

func TestHowLinkReturnsInfo(t *testing.T) {
	x := setup(t, files{"apps/hub.md": "---\nname: hub\nlinks:\n  - to: orders\n    info: reads /api/outcomes\n" +
		"    auth: env:HUB_TOKEN\n    read_only_commands: [\"GET /api/outcomes\"]\n---\n"})
	match := how(t, x, "hub", "orders").Links[0]
	want(t, []any{match.Info, match.Auth, match.ReadOnlyCommands}, []any{"reads /api/outcomes", "env:HUB_TOKEN", []string{"GET /api/outcomes"}})
	want(t, links(t, x, "hub", "out").Links[0].Info, "reads /api/outcomes")
	if !hasHit(search(t, x, "outcomes"), "hub") {
		t.Error("link info is not searched")
	}
}

func TestMissReasons(t *testing.T) {
	x := setup(t, files{
		"apps/hub.md":        "---\nname: hub\nrepo: orders\npath: web\nconnections:\n  - { role: logs, connector: l }\n---\n",
		"apps/job-hunter.md": "---\nname: job-hunter\nconnections:\n  - { role: database, connector: pg }\n---\n",
		"apps/crm.md":        "---\nname: [broken\n---\n",
	})
	miss := func(target string) *model.NoMatch { return answered[*model.NoMatch](t)(x.How("hub", target)) }

	notRecorded := miss("Database")
	want(t, []any{notRecorded.Reason, notRecorded.RecordedFor, notRecorded.RecordIn, notRecorded.AppDir}, []any{"role_not_recorded",
		[]string{"job-hunter"}, filepath.Join(x.ContextDir, "apps/hub.md"), filepath.Join(x.ContextDir, "../orders/web")})

	typo := miss("databse")
	want(t, typo.Reason, "unknown_target")
	want(t, typo.Suggestions[0], "database")
	if nothing := miss("zzz"); !slices.Contains(nothing.Suggestions, "logs") {
		t.Errorf("no roles to choose from in %v", nothing.Suggestions)
	}

	want(t, miss("job-hunter").Reason, "app_not_linked")

	for _, broken := range []*model.NoMatch{miss("crm")} {
		want(t, []any{broken.Reason, broken.File}, []any{"file_broken", filepath.Join(x.ContextDir, "apps/crm.md")})
	}
	asApp := answered[*model.NotFound](t)(x.How("crm", "logs"))
	want(t, []any{asApp.Reason, asApp.File}, []any{"file_broken", filepath.Join(x.ContextDir, "apps/crm.md")})

	unknown := answered[*model.NotFound](t)(x.GetApp("zzz"))
	want(t, unknown.Reason, "unknown_app")
	want(t, unknown.Apps, []string{"hub", "job-hunter", "orders", "payments", "web-checkout"})
	if near := answered[*model.NotFound](t)(x.GetApp("ordres")); near.Apps != nil {
		t.Errorf("apps listed despite suggestions: %v", near.Apps)
	}
}

func TestNoGraphNoteElsewhere(t *testing.T) {
	x := setup(t, nil)
	apps, err1 := x.ListApps()
	here, err2 := x.Here(x.ContextDir)
	logs, err3 := x.How("orders", "logs")
	out, err := json.Marshal([]any{apps, here, search(t, x, "orders"), logs})
	if err := errors.Join(err, err1, err2, err3); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(out), "graph") {
		t.Errorf("answers talk about the code graph: %s", out)
	}
	want(t, how(t, x, "web-checkout", "orders").Coverage.Graph, "never")
	want(t, answered[*model.AppAnswer](t)(x.GetApp("orders")).Coverage.Graph, "never")
}

func TestConnectorAppCountsAsLink(t *testing.T) {
	x := setup(t, files{
		"apps/pulse.md":  "---\nname: pulse\nconnections:\n  - { role: metrics, connector: beacon }\n---\n",
		"apps/notes.md":  "---\nname: notes\nconnections:\n  - { role: runtime, connector: beacon, info: POST /api/ingest }\n---\n",
		"+workspace.yml": "connectors: { beacon: { app: Pulse }, opensearch: {} }\n",
	})
	in := links(t, x, "pulse", "in").Links
	if len(in) != 1 || in[0].From != "notes" || in[0].To != "pulse" || in[0].Info != "POST /api/ingest" {
		t.Fatalf("links into pulse = %+v", in)
	}
	if asked := how(t, x, "notes", "pulse"); len(asked.Links) != 1 || len(asked.Connections) != 0 {
		t.Errorf("how notes pulse = %+v", asked)
	}
	saveGraph(t, x, codeLink("notes", "pulse", 3))
	if merged := links(t, x, "notes", "out").Links; len(merged) != 1 || len(merged[0].Evidence) != 1 {
		t.Errorf("code evidence is not on the same link: %+v", merged)
	}
}

func TestEveryConnectionThroughAConnectorAppIsKept(t *testing.T) {
	x := setup(t, files{
		"+workspace.yml": "connectors:\n  pulse: { app: payments }\n",
		"apps/x.md": "---\nname: x\nlinks: [{ to: payments }]\nconnections:\n" +
			"  - { role: logs, connector: pulse, info: one, read_only_commands: [a] }\n" +
			"  - { role: metrics, connector: pulse, info: two, skills: [{ do: q, skill: opensearch-errors, when: w }] }\n---\n",
	})
	infos := map[any]int{}
	for _, m := range how(t, x, "x", "payments").Links {
		infos[m.Info] = len(m.ReadOnlyCommands) + len(m.Skills)
	}
	want(t, infos, map[any]int{nil: 0, "one": 1, "two": 1})
}

// Asked by the app behind it, a connection says the same as asked by its role.
func TestHowConnectorAppSaysWhatTheConnectionSays(t *testing.T) {
	x := setup(t, files{
		"apps/notes.md": "---\nname: notes\nconnections:\n  - { role: metrics, connector: beacon }\n---\n",
		"+workspace.yml": "connectors:\n  beacon: { app: payments, url: http://beacon, skills: [{ do: q, skill: opensearch-errors, when: w }] }\n" +
			"roles:\n  - { name: metrics, skills: [{ do: read, skill: reading, when: w }] }\n",
	})
	byRole, byApp := how(t, x, "notes", "metrics").Connections[0], how(t, x, "notes", "payments").Links[0]
	want(t, []any{byApp.ConnectorInfo, byApp.RoleDescription, byApp.HowLists}, []any{byRole.ConnectorInfo, byRole.RoleDescription, byRole.HowLists})
	want(t, len(byApp.Skills), 2)
}

func TestHowDocsAndRuntimeAnswerFromAppFields(t *testing.T) {
	x := setup(t, files{
		"apps/shop.md": "---\nname: shop\nrepo: orders\ndocs:\n  - { title: Guide, path: README.md }\n" +
			"deployments:\n  - { name: shop-web, image: shop:1, legacy: [x] }\n---\n",
	})
	// The repo is not on this machine yet.
	away := how(t, x, "shop", "docs")
	want(t, away.Docs, []model.Doc{{Title: "Guide", Path: "README.md"}})
	if !away.Found || !strings.Contains(strings.Join(away.Warnings, ";"), "repo orders") {
		t.Errorf("answer = %+v", away)
	}
	whole := answered[*model.AppAnswer](t)(x.GetApp("shop"))
	want(t, whole.App.Docs, away.Docs)
	if !strings.Contains(strings.Join(whole.Warnings, ";"), "no directory found for repo orders") {
		t.Errorf("warnings = %v", whole.Warnings)
	}
	dir := filepath.Join(x.ContextDir, "../orders")
	if err := os.Mkdir(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	here := how(t, x, "shop", "Docs")
	want(t, here.Docs, []model.Doc{{Title: "Guide", Path: filepath.Join(dir, "README.md")}})
	if !here.Found || strings.Contains(strings.Join(here.Warnings, ";"), "repo orders") || here.Deployments != nil {
		t.Errorf("answer = %+v", here)
	}
	run := how(t, x, "shop", "runtime")
	want(t, run.Deployments, []map[string]any{{"name": "shop-web", "image": "shop:1"}})
	if !run.Found || run.Docs != nil {
		t.Errorf("answer = %+v", run)
	}
	want(t, answered[*model.NoMatch](t)(x.How("shop", "logs")).RecordedRoles, []string{"docs", "runtime"})
}

func TestAnswersCarryConfidence(t *testing.T) {
	x := setup(t, files{"apps/hub.md": "---\nname: hub\nconnections:\n  - { role: logs, connector: l, confidence: 0.5 }\n" +
		"links:\n  - { to: orders, confidence: 0.5 }\n---\n"})
	app := answered[*model.AppAnswer](t)(x.GetApp("hub")).App
	for _, m := range []model.Match{how(t, x, "hub", "logs").Connections[0], how(t, x, "hub", "orders").Links[0], app.Connections[0], app.Links[0]} {
		if m.Confidence == nil || *m.Confidence != 0.5 {
			t.Errorf("confidence of %+v = %v", m, m.Confidence)
		}
	}
}

func TestSearchFindsAuthCommandAndImage(t *testing.T) {
	x := setup(t, files{"apps/hub.md": "---\nname: hub\nconnections:\n  - { role: logs, connector: l, auth: \"env:WOMBAT_TOKEN\" }\n" +
		"  - { role: metrics, connector: m, read_only_commands: [\"kubectl get numbat\"] }\n" +
		"links:\n  - { to: orders, auth: \"env:BILBY_KEY\", read_only_commands: [\"GET /quokka\"] }\n" +
		"deployments:\n  - { name: hub, image: \"registry/dingo:2\", client_secret: Zq9xxSECRET }\n---\n"})
	for _, word := range []string{"WOMBAT_TOKEN", "numbat", "BILBY_KEY", "quokka", "dingo"} {
		if !hasHit(search(t, x, word), "hub") {
			t.Errorf("%s does not find hub", word)
		}
	}
	if hasHit(search(t, x, "Zq9xxSECRET"), "hub") {
		t.Error("a secret is searchable")
	}
}
