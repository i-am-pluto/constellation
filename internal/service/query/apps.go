// Package query answers questions about apps from the index of a context repo.
package query

import (
	"maps"
	"path/filepath"
	"slices"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

func (x *Index) ListApps() (out model.AppList, err error) {
	err = x.Snapshot(func() error {
		apps, err := x.Apps()
		if err != nil {
			return err
		}
		out.Apps = []model.AppSummary{}
		for _, a := range apps {
			out.Apps = append(out.Apps, model.AppSummary{Name: a.Name, Description: shared.Redact(a.Description), Owners: a.Owners})
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}

// citedRepoDirs gives the directory of every repo cited, and of the app's own, so that files can be opened.
func (x *Index) citedRepoDirs(own string, evidence []model.Evidence) map[string]string {
	dirs, cited := repo.RepoDirs(x.ContextDir), map[string]string{}
	add := func(key string) {
		if dir, ok := dirs[key]; ok {
			cited[key] = dir
		}
	}
	add(own)
	for _, e := range evidence {
		add(e.Repo)
	}
	return cited
}

// view is the app with its links and connections as `how` answers them, and paths that can be opened.
func (x *Index) view(names AppNames, app model.App) (model.AppView, error) {
	out := model.AppView{App: app, Links: []model.Match{}, Connections: []model.Match{}, Body: app.Body}
	ws := repo.TryReadWorkspace(x.ContextDir)
	links, err := x.links(names, ws, app.Name, "out")
	if err != nil {
		return out, err
	}
	for _, l := range links {
		out.Links = append(out.Links, x.linkMatch(l))
	}
	for _, c := range app.Connections {
		out.Connections = append(out.Connections, connectionMatch(x.ContextDir, c, ws))
	}
	if dir, ok := repo.RepoDirs(x.ContextDir)[app.Repo]; ok {
		for i, doc := range out.Docs {
			if doc.Path != "" && !filepath.IsAbs(doc.Path) {
				out.Docs[i].Path = filepath.Join(dir, doc.Path)
			}
		}
	}
	for i, deployment := range out.Deployments {
		maps.DeleteFunc(deployment, func(key string, _ any) bool { return isResidue(key) })
		out.Deployments[i] = shared.RedactValue("", deployment).(map[string]any)
	}
	redactText(&out)
	return out, nil
}

// redactText removes secrets from the free text that is shown as written.
func redactText(out *model.AppView) {
	out.Description, out.Body = shared.Redact(out.Description), shared.Redact(out.Body)
	for i := range out.Facts {
		out.Facts[i].Fact = shared.Redact(out.Facts[i].Fact)
	}
	for i, doc := range out.Docs {
		out.Docs[i].Title, out.Docs[i].URL = shared.Redact(doc.Title), shared.Redact(doc.URL)
	}
}

// GetApp answers with an *AppAnswer or a *NotFound.
func (x *Index) GetApp(name string) (out any, err error) {
	err = x.Snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		slug, ok := names.Resolve(name)
		if !ok {
			out, err = x.notFound(name, names)
			return err
		}
		app, err := x.App(slug)
		if err != nil {
			return err
		}
		view, err := x.view(names, app)
		if err != nil {
			return err
		}
		notes, err := x.linkNotes(slug)
		if err != nil {
			return err
		}
		var evidence []model.Evidence
		for _, m := range slices.Concat(view.Links, view.Connections) {
			evidence = append(evidence, m.Evidence...)
		}
		for _, f := range app.Facts {
			evidence = append(evidence, f.Evidence...)
		}
		coverage, err := x.coverage()
		out = &model.AppAnswer{Found: true, App: view, Notes: notes, Repos: x.citedRepoDirs(app.Repo, evidence), Coverage: coverage}
		return err
	})
	return out, err
}
