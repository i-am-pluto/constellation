package query_test

import (
	"path/filepath"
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
		Roles: []string{"logs"}, Links: []string{"payments"}, Notes: []string{noGraphNote}})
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
