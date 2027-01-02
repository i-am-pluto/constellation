// Package query answers questions about apps from the index of a context repo.
package query

import (
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"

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
			out.Apps = append(out.Apps, model.AppSummary{Name: a.Name, Description: a.Description, Owners: a.Owners})
		}
		out.Warnings, err = x.warnings()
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

// openable makes what is answered from the app itself usable: paths of docs are absolute when its repo is
// on this machine, and no import leftovers are in its deployments. A path that must not be opened is left
// out, and the warnings say why.
func openable(app *model.App, dirs map[string]string) (warnings []string) {
	dir := dirs[app.Repo]
	if stat, err := os.Stat(dir); err != nil || !stat.IsDir() {
		dir = ""
	}
	for i, doc := range app.Docs {
		if doc.Path == "" {
			continue
		}
		if why := repo.UnsafeDocPath(dir, doc.Path); why != "" {
			app.Docs[i].Path = ""
			warnings = append(warnings, fmt.Sprintf("docs[%d].path of %s is left out: %s", i, app.Name, why))
		} else if dir != "" {
			app.Docs[i].Path = filepath.Join(dir, doc.Path)
		}
	}
	for _, deployment := range app.Deployments {
		maps.DeleteFunc(deployment, func(key string, _ any) bool { return isResidue(key) })
	}
	return warnings
}

// docWarnings says why a doc that went through openable still has a path that cannot be opened.
func docWarnings(repoKey string, docs []model.Doc) []string {
	relative := func(d model.Doc) bool { return d.Path != "" && !filepath.IsAbs(d.Path) }
	if repoKey == "" || !slices.ContainsFunc(docs, relative) {
		return nil
	}
	return []string{fmt.Sprintf("no directory found for repo %s: the paths of its docs are relative to it", repoKey)}
}

// view is the app with its links and connections as `how` answers them, and paths that can be opened.
func (x *Index) view(names AppNames, app model.App, ws *model.Workspace, roles []model.Role) (model.AppView, []string, error) {
	dirs := repo.RepoDirs(x.ContextDir)
	warnings := openable(&app, dirs)
	out := model.AppView{App: app, Body: app.Body, NotRecorded: Gaps(app, roles), Unchecked: Unchecked(app, roles)}
	links, err := x.links(names, ws, app.Name, "out")
	if err != nil {
		return out, warnings, err
	}
	for _, l := range links {
		out.Links = append(out.Links, x.linkMatch(dirs, l, ws))
	}
	for _, c := range app.Connections {
		out.Connections = append(out.Connections, connectionMatch(x.ContextDir, dirs, c, ws))
	}
	return out, warnings, nil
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
			out, err = x.NotFound(name, names)
			return err
		}
		app, err := x.App(slug)
		if err != nil {
			return err
		}
		ws := repo.TryReadWorkspace(x.ContextDir)
		roles, gapWarnings := gapRoles(ws)
		view, docsLeftOut, err := x.view(names, app, ws, roles)
		if err != nil {
			return err
		}
		warnings, err := x.linkWarnings(slug)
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
		if app.Placement != nil {
			evidence = append(evidence, app.Placement.Evidence...)
		}
		coverage, err := x.coverage()
		warnings = slices.Concat(warnings, docsLeftOut, docWarnings(app.Repo, view.Docs), gapWarnings)
		out = &model.AppAnswer{Found: true, App: view, Warnings: warnings, Repos: x.citedRepoDirs(app.Repo, evidence), Coverage: coverage}
		return err
	})
	return out, err
}

// AppsOn lists the apps whose placement selects a target with that value. One that looks its places up,
// or records none, cannot be told and is named in a warning instead.
func (x *Index) AppsOn(on string) (out model.AppList, err error) {
	level, value, ok := strings.Cut(on, "=")
	if !ok || level == "" || value == "" {
		return out, model.Errorf(model.CodeUsage, "--on takes level=value")
	}
	env, err := repo.ReadEnvironment(x.ContextDir)
	switch {
	case err != nil:
		return out, model.Errorf(model.CodeInvalidFile, "%s cannot be read; `%s check` says why", model.EnvironmentFile, shared.CLIName)
	case env == nil:
		return out, model.Errorf(model.CodeNotFound, "there is no %s", model.EnvironmentFile)
	case !slices.Contains(env.Levels, level):
		return out, model.Errorf(model.CodeNotFound, "%q is not a level; they are %s", level, strings.Join(env.Levels, ", "))
	}
	err = x.Snapshot(func() error {
		apps, err := x.Apps()
		if err != nil {
			return err
		}
		out.Apps = []model.AppSummary{}
		var unknown []string
		for _, a := range apps {
			p := a.Placement
			switch {
			case p == nil || p.Lookup != nil:
				unknown = append(unknown, a.Name)
			case slices.ContainsFunc(env.Targets, func(t map[string]string) bool {
				return t[level] == value && slices.ContainsFunc(p.Targets, func(e model.PlacementTarget) bool { return env.Places(e, t) })
			}):
				out.Apps = append(out.Apps, model.AppSummary{Name: a.Name, Description: a.Description, Owners: a.Owners})
			}
		}
		out.Warnings, err = x.warnings()
		if len(unknown) > 0 {
			out.Warnings = append(out.Warnings, "not told, as they look their placement up or record none: "+strings.Join(unknown, ", "))
		}
		if !slices.ContainsFunc(env.Targets, func(t map[string]string) bool { return t[level] == value }) {
			out.Warnings = append(out.Warnings, "no target listed in "+model.EnvironmentFile+" has "+on)
		}
		if env.Source != nil {
			out.Warnings = append(out.Warnings, "the targets listed in "+model.EnvironmentFile+" may not be all of them")
		}
		return err
	})
	return out, err
}
