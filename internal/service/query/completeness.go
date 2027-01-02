package query

import (
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

const noExpectedRoleWarning = "no role is marked expected; gaps are not computed"

// Gaps is what an app should record and does not: the expected roles nothing answers, in list order, then
// `owners`. It is what tells a reader that silence means "not looked at", not "there is none".
func Gaps(app model.App, roles []model.Role) []string {
	var gaps []string
	for _, role := range roles {
		if role.Expected && !answers(app, role.Name) {
			gaps = append(gaps, role.Name)
		}
	}
	if len(app.Owners) == 0 {
		gaps = append(gaps, "owners")
	}
	return gaps
}

// Unchecked is the expected roles with a connection whose commands have no `checked` date, in list order.
// It tells a reader which commands have only been written down, not seen to work.
func Unchecked(app model.App, roles []model.Role) []string {
	var unchecked []string
	for _, role := range roles {
		if role.Expected && slices.ContainsFunc(app.Connections, func(c model.Connection) bool {
			return strings.EqualFold(c.Role, role.Name) && len(c.ReadOnlyCommands) > 0 && c.Checked == ""
		}) {
			unchecked = append(unchecked, role.Name)
		}
	}
	return unchecked
}

// answers says whether the app records the role or why it does not apply. A stale or disputed
// connection does not count: it may well be wrong.
func answers(app model.App, role string) bool {
	if _, excused := notApplicable(app, role); excused {
		return true
	}
	if role == model.DocsRole && len(app.Docs) > 0 || role == model.RuntimeRole && len(app.Deployments) > 0 {
		return true
	}
	return slices.ContainsFunc(app.Connections, func(c model.Connection) bool {
		return strings.EqualFold(c.Role, role) && c.Status != "stale" && c.Status != "disputed"
	})
}

// notApplicable is why the app says the role does not apply to it.
func notApplicable(app model.App, role string) (string, bool) {
	for name, why := range app.NotApplicable {
		if strings.EqualFold(name, role) {
			return why, true
		}
	}
	return "", false
}

// gapRoles is the roles to look for gaps in, none without a readable workspace, and what to say when
// that list expects nothing.
func gapRoles(ws *model.Workspace) ([]model.Role, []string) {
	if ws == nil {
		return nil, nil
	}
	roles := repo.ConnectionRoles(*ws)
	if !slices.ContainsFunc(roles, func(r model.Role) bool { return r.Expected }) {
		return roles, []string{noExpectedRoleWarning}
	}
	return roles, nil
}
