package index

import (
	"constellation/internal/repo"
)

type AppSummary struct {
	Name        string   `json:"name"`
	Description string   `json:"description,omitempty"`
	Owners      []string `json:"owners"`
}

type AppList struct {
	Apps  []AppSummary `json:"apps"`
	Notes []string     `json:"notes"`
}

func (x *Index) ListApps() (out AppList, err error) {
	err = x.snapshot(func() error {
		apps, err := x.storedApps("SELECT data FROM apps ORDER BY slug")
		if err != nil {
			return err
		}
		out.Apps = []AppSummary{}
		for _, a := range apps {
			out.Apps = append(out.Apps, AppSummary{a.Name, a.Description, a.Owners})
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}

// citedRepoDirs gives the directory of every repo cited, so evidence can be opened.
func (x *Index) citedRepoDirs(evidence []repo.Evidence) map[string]string {
	dirs, cited := repo.RepoDirs(x.ContextDir), map[string]string{}
	for _, e := range evidence {
		if dir, ok := dirs[e.Repo]; ok {
			cited[e.Repo] = dir
		}
	}
	return cited
}

type AppAnswer struct {
	Found bool              `json:"found"`
	App   repo.App          `json:"app"`
	Notes []string          `json:"notes"`
	Repos map[string]string `json:"repos"`
}

// GetApp answers with an *AppAnswer or a *NotFound.
func (x *Index) GetApp(name string) (out any, err error) {
	err = x.snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		slug, ok := names.Resolve(name)
		if !ok {
			out, err = x.notFound(name, names)
			return err
		}
		app, err := x.storedApp(slug)
		if err != nil {
			return err
		}
		notes, err := x.notes()
		var evidence []repo.Evidence
		for _, l := range app.Links {
			evidence = append(evidence, l.Evidence...)
		}
		for _, c := range app.Connections {
			evidence = append(evidence, c.Evidence...)
		}
		for _, f := range app.Facts {
			evidence = append(evidence, f.Evidence...)
		}
		out = &AppAnswer{true, app, notes, x.citedRepoDirs(evidence)}
		return err
	})
	return out, err
}
