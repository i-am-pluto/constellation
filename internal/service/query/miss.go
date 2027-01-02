package query

import (
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

// explain says why nothing matched: the record is missing, or the question names nothing.
func (x *Index) explain(miss *model.NoMatch, names AppNames, app model.App, ws *model.Workspace) error {
	if why, excused := notApplicable(app, miss.Asked); excused {
		miss.Reason, miss.Why = model.ReasonNotApplicable, why
		return nil
	}
	if ws == nil {
		ws = &model.Workspace{}
	}
	apps, err := x.Apps()
	if err != nil {
		return err
	}
	var roles []string
	for _, role := range repo.ConnectionRoles(*ws) {
		roles = append(roles, role.Name)
	}
	for _, a := range apps {
		if slices.ContainsFunc(a.RecordedRoles(), func(r string) bool { return strings.EqualFold(r, miss.Asked) }) {
			miss.RecordedFor = append(miss.RecordedFor, a.Name)
		}
	}
	isRole := len(miss.RecordedFor) > 0 || slices.ContainsFunc(roles, func(r string) bool { return strings.EqualFold(r, miss.Asked) })
	_, isApp := names.Resolve(miss.Asked)
	switch {
	case isRole:
		miss.Reason = model.ReasonRoleNotRecorded
	case isApp:
		miss.Reason = model.ReasonAppNotLinked
	default:
		if miss.File, err = x.BrokenAppFile(miss.Asked); err != nil {
			return err
		}
		if miss.File != "" {
			miss.Reason = model.ReasonFileBroken
			return nil
		}
		miss.Reason, miss.Suggestions = model.ReasonUnknownTarget, suggestTargets(miss.Asked, roles, names)
		return nil
	}
	miss.RecordIn = filepath.Join(x.ContextDir, model.AppsDir, app.Name+model.MarkdownExt)
	miss.AppDir = appDir(app, repo.RepoDirs(x.ContextDir))
	return nil
}

// appDir is where the app's code is, "" when its repo has no directory.
func appDir(app model.App, repoDirs map[string]string) string {
	dir, ok := repoDirs[app.Repo]
	if !ok || app.Path == nil {
		return dir
	}
	return filepath.Join(dir, cleanDir(*app.Path))
}

// suggestTargets is the closest roles and apps; when nothing is close, every role.
func suggestTargets(asked string, roles []string, names AppNames) []string {
	var out []string
	for _, role := range roles {
		if likeness(normalize(asked), role) > 0 {
			out = append(out, role)
		}
	}
	out = append(out, names.Suggest(asked)...)
	if len(out) == 0 {
		return roles
	}
	out = unique(out)
	return out[:min(maxSuggestions, len(out))]
}
