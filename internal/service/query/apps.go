// Package query answers questions about apps from the index of a context repo.
package query

import (
	"constellation/internal/model"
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
			out.Apps = append(out.Apps, model.AppSummary{Name: a.Name, Description: a.Description, Owners: a.Owners})
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}

// citedRepoDirs gives the directory of every repo cited, so evidence can be opened.
func (x *Index) citedRepoDirs(evidence []model.Evidence) map[string]string {
	dirs, cited := repo.RepoDirs(x.ContextDir), map[string]string{}
	for _, e := range evidence {
		if dir, ok := dirs[e.Repo]; ok {
			cited[e.Repo] = dir
		}
	}
	return cited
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
		notes, err := x.notes()
		if err != nil {
			return err
		}
		var evidence []model.Evidence
		for _, l := range app.Links {
			evidence = append(evidence, l.Evidence...)
		}
		for _, c := range app.Connections {
			evidence = append(evidence, c.Evidence...)
		}
		for _, f := range app.Facts {
			evidence = append(evidence, f.Evidence...)
		}
		coverage, err := x.coverage()
		out = &model.AppAnswer{Found: true, App: app, Notes: notes, Repos: x.citedRepoDirs(evidence), Coverage: coverage}
		return err
	})
	return out, err
}
