package query_test

import (
	"slices"
	"testing"

	"constellation/internal/model"
	. "constellation/internal/service/query"
)

// everyGap is what an app with nothing recorded lacks under the default roles.
var everyGap = []string{"logs", "metrics", "alerts", "runtime", "database", "docs", "cost", "api", "config", "external", "owners"}

func without(values []string, gone ...string) []string {
	return slices.DeleteFunc(slices.Clone(values), func(v string) bool { return slices.Contains(gone, v) })
}

func view(t *testing.T, x *Index, name string) *model.AppAnswer {
	t.Helper()
	return answered[*model.AppAnswer](t)(x.GetApp(name))
}

const noExpected = "no role is marked expected; gaps are not computed"

func TestNotRecordedListsExpectedRolesAndOwners(t *testing.T) {
	x := setup(t, files{
		"apps/bare.md": "---\nname: bare\n---\n",
		"apps/some.md": "---\nname: some\nowners: [us]\nconnections:\n  - { role: logs, connector: l }\n" +
			"  - { role: metrics, connector: m, status: stale }\n  - { role: alerts, connector: a, status: disputed }\n" +
			"  - { role: traces, connector: t }\n---\n",
	})
	want(t, view(t, x, "bare").App.NotRecorded, everyGap)
	want(t, view(t, x, "some").App.NotRecorded, without(everyGap, "logs", "owners"))
}

func TestNotApplicableRemovesTheGapAndAnswersHow(t *testing.T) {
	x := setup(t, files{"apps/quiet.md": "---\nname: quiet\nnot_applicable: { database: keeps no data }\n---\n"})
	answer := view(t, x, "quiet")
	want(t, answer.App.NotRecorded, without(everyGap, "database"))
	want(t, answer.App.NotApplicable, map[string]string{"database": "keeps no data"})
	miss := answered[*model.NoMatch](t)(x.How("quiet", "Database"))
	want(t, []any{miss.Found, miss.Reason, miss.Why, miss.RecordIn}, []any{false, "not_applicable", "keeps no data", ""})
}

func TestDeploymentsAndDocsSatisfyTheirRoles(t *testing.T) {
	x := setup(t, files{
		"apps/shop.md": "---\nname: shop\ndocs:\n  - { title: Guide, url: http://x }\ndeployments:\n  - { name: shop }\n---\n",
		"apps/bare.md": "---\nname: bare\n---\n",
	})
	want(t, view(t, x, "shop").App.NotRecorded, without(everyGap, "docs", "runtime"))
	for role, apps := range map[string][]string{"docs": {"orders", "shop"}, "runtime": {"shop"}} {
		miss := answered[*model.NoMatch](t)(x.How("bare", role))
		want(t, []any{miss.Reason, miss.RecordedFor}, []any{"role_not_recorded", apps})
	}
}

func TestCustomRolesDecideWhatIsExpected(t *testing.T) {
	x := setup(t, files{
		"+workspace.yml": "roles: [logs, { name: flags, expected: true }, { name: queue, expected: true }]\n",
		"apps/bare.md":   "---\nname: bare\nconnections:\n  - { role: queue, connector: q }\n---\n",
	})
	answer := view(t, x, "bare")
	want(t, answer.App.NotRecorded, []string{"flags", "owners"})
	if slices.Contains(answer.Warnings, noExpected) {
		t.Errorf("warnings = %v", answer.Warnings)
	}
}

func TestCustomRolesWithoutExpectedSayGapsUnknown(t *testing.T) {
	x := setup(t, files{"+workspace.yml": "roles: [logs, database]\n", "apps/bare.md": "---\nname: bare\n---\n"})
	answer := view(t, x, "bare")
	want(t, answer.App.NotRecorded, []string{"owners"})
	if !slices.Contains(answer.Warnings, noExpected) {
		t.Errorf("warnings = %v", answer.Warnings)
	}
}

func TestBrokenWorkspaceGivesNoRoleGaps(t *testing.T) {
	x := setup(t, files{"workspace.yml": "roles: [\n", "apps/bare.md": "---\nname: bare\n---\n"})
	answer := view(t, x, "bare")
	want(t, answer.App.NotRecorded, []string{"owners"})
	if slices.Contains(answer.Warnings, noExpected) {
		t.Errorf("warnings = %v", answer.Warnings)
	}
}
