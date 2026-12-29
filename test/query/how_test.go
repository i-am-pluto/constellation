package query_test

import (
	"encoding/json"
	"errors"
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
	match := how(t, x, "orders", "LOGS").Matches[0]
	want(t, match.Edge, "connection")
	want(t, match.Connector, map[string]any{"account": "logs.example"})
	var got [][3]string
	for _, s := range match.Skills {
		got = append(got, [3]string{s.Skill, s.Source, s.When})
	}
	want(t, got, [][3]string{
		{"opensearch-errors", "edge", "searching orders errors"},
		{"opensearch-basics", "connector", "any query"},
	})
	present, absent := match.Skills[0], match.Skills[1]
	if !strings.HasSuffix(present.Path, filepath.Join("skills", "opensearch-errors", "SKILL.md")) || !absent.Missing {
		t.Errorf("present = %+v, absent = %+v", present, absent)
	}
}

func TestHowReturnsEveryConnectionOfARole(t *testing.T) {
	x := setup(t, files{"apps/two.md": "---\nname: two\nconnections:\n  - { role: logs, use: a }\n  - { role: logs, use: b }\n---\n"})
	var uses []string
	for _, m := range how(t, x, "two", "logs").Matches {
		uses = append(uses, m.Use)
	}
	want(t, uses, []string{"a", "b"})
}

func TestHowCrossesALinkByTheAliasOfItsTarget(t *testing.T) {
	x := setup(t, nil)
	match := how(t, x, "web-checkout", "order-service").Matches[0]
	if match.Edge != "link" || match.To != "orders" {
		t.Errorf("match = %+v", match)
	}
	want(t, len(how(t, x, "orders", "payments").Matches[0].Skills), 2)
}

func TestHowReturnsALinkFoundOnlyInCode(t *testing.T) {
	x := setup(t, nil)
	saveGraph(t, x, codeLink("payments", "web-checkout", 3))
	match := how(t, x, "payments", "web-checkout").Matches[0]
	if match.Edge != "link" || match.FoundIn != "graph" || len(match.Skills) != 0 {
		t.Errorf("match = %+v", match)
	}
}

func TestHowWarnsAMissingLinkMayBeUndetectableOrUnreadable(t *testing.T) {
	x := setup(t, files{
		"apps/worker.md": "---\nname: worker\nrepo: orders\n---\n",
		"+workspace.yml": "connectors: { x: { skills: [{ do: q, skill: Bad, when: w }] } }\n",
	})
	notes := strings.Join(answered[*model.NoMatch](t)(x.How("worker", "orders")).Notes, ";")
	for _, part := range []string{"same repo", "workspace.yml cannot be read"} {
		if !strings.Contains(notes, part) {
			t.Errorf("notes = %q, want %q", notes, part)
		}
	}
}

func TestHowMatchesATargetWithoutAnAppFileWhateverTheCase(t *testing.T) {
	x := setup(t, files{"apps/shop.md": "---\nname: shop\nconnections:\n  - { role: Stripe, use: s }\nlinks:\n" +
		"  - to: Stripe\n    skills:\n      - { do: q, skill: s, when: first }\n      - { do: q, skill: s, when: second }\n---\n"})
	matches := how(t, x, "shop", "stripe").Matches
	if len(matches) != 2 || matches[0].Edge != "connection" || matches[1].Edge != "link" {
		t.Fatalf("matches = %+v", matches)
	}
	var when []string
	for _, s := range matches[1].Skills {
		when = append(when, s.When)
	}
	want(t, when, []string{"first", "second"})
}

func TestHowWithNoMatchSaysWhatTheAppHas(t *testing.T) {
	x := setup(t, nil)
	want(t, answered[*model.NoMatch](t)(x.How("orders", "metrics")), &model.NoMatch{Found: false, App: "orders", Asked: "metrics",
		Reason: "role_not_recorded", AppDir: filepath.Join(x.ContextDir, "../orders"), RecordIn: filepath.Join(x.ContextDir, "apps/orders.md"),
		Roles: []string{"logs"}, Links: []string{"payments"}, Notes: []string{}})
	answered[*model.NotFound](t)(x.How("ordres", "logs"))
}

func TestHowLinkReturnsInfo(t *testing.T) {
	x := setup(t, files{"apps/hub.md": "---\nname: hub\nlinks:\n  - to: orders\n    info: reads /api/outcomes\n" +
		"    auth: env:HUB_TOKEN\n    read: [\"GET /api/outcomes\"]\n---\n"})
	match := how(t, x, "hub", "orders").Matches[0]
	want(t, []any{match.Info, match.Auth, match.Read}, []any{"reads /api/outcomes", "env:HUB_TOKEN", []string{"GET /api/outcomes"}})
	want(t, links(t, x, "hub", "out").Links[0].Info, "reads /api/outcomes")
	if !hasHit(search(t, x, "outcomes"), "hub") {
		t.Error("link info is not searched")
	}
}

func TestMissReasons(t *testing.T) {
	x := setup(t, files{
		"apps/hub.md":        "---\nname: hub\nrepo: orders\npath: web\nconnections:\n  - { role: logs, use: l }\n---\n",
		"apps/job-hunter.md": "---\nname: job-hunter\nconnections:\n  - { role: database, use: pg }\n---\n",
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
		"apps/pulse.md":  "---\nname: pulse\nconnections:\n  - { role: metrics, use: beacon }\n---\n",
		"apps/notes.md":  "---\nname: notes\nconnections:\n  - { role: runtime, use: beacon, info: POST /api/ingest }\n---\n",
		"+workspace.yml": "connectors: { beacon: { app: Pulse }, opensearch: {} }\n",
	})
	in := links(t, x, "pulse", "in").Links
	if len(in) != 1 || in[0].From != "notes" || in[0].To != "pulse" || in[0].Info != "POST /api/ingest" {
		t.Fatalf("links into pulse = %+v", in)
	}
	want(t, how(t, x, "notes", "pulse").Matches[0].Edge, "link")
	saveGraph(t, x, codeLink("notes", "pulse", 3))
	if merged := links(t, x, "notes", "out").Links; len(merged) != 1 || len(merged[0].Evidence) != 1 {
		t.Errorf("code evidence is not on the same link: %+v", merged)
	}
}

func TestEveryConnectionThroughAConnectorAppIsKept(t *testing.T) {
	x := setup(t, files{
		"+workspace.yml": "connectors:\n  pulse: { app: payments }\n",
		"apps/x.md": "---\nname: x\nlinks: [{ to: payments }]\nconnections:\n" +
			"  - { role: logs, use: pulse, info: one, read: [a] }\n" +
			"  - { role: metrics, use: pulse, info: two, skills: [{ do: q, skill: opensearch-errors, when: w }] }\n---\n",
	})
	infos := map[any]int{}
	for _, m := range how(t, x, "x", "payments").Matches {
		infos[m.Info] = len(m.Read) + len(m.Skills)
	}
	want(t, infos, map[any]int{nil: 0, "one": 1, "two": 1})
}
