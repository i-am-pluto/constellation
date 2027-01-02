package query

import (
	"maps"
	"slices"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

// sureConfidence is the lowest confidence a link may be recorded with and still be relied on.
const sureConfidence = 0.8

// sure says whether a link is one to rely on: current, not doubted, and by a person or backed by evidence.
func sure(o model.Origin) bool {
	return (o.Status == "" || o.Status == "current") && (o.Confidence == nil || *o.Confidence >= sureConfidence) &&
		(o.By == "person" || len(o.Evidence) > 0)
}

// doubts is what can make an edge stale besides what its links say of themselves.
type doubts struct {
	apps       map[string]model.App
	dirs       map[string]string
	staleRepos []string
}

// staleEnd says whether an end is in a repo the code graph is not current for. An end that is no app
// is a repo key, standing in for the app that could not be told apart.
func (d doubts) staleEnd(name string) bool {
	if app, ok := d.apps[name]; ok {
		name = app.Repo
	}
	return slices.Contains(d.staleRepos, name)
}

func (d doubts) staleEvidence(e model.Evidence) bool {
	if slices.Contains(d.staleRepos, e.Repo) {
		return true
	}
	code, _ := repo.VerifyEvidence(d.dirs, e)
	return code != ""
}

func appendNew(values []string, value string) []string {
	if slices.Contains(values, value) {
		return values
	}
	return append(values, value)
}

// edges merges the links of each pair of apps; rows are sorted by their ends.
func (d doubts) edges(rows []model.LinkRow) []model.GraphEdge {
	edges := []model.GraphEdge{}
	for _, r := range rows {
		if n := len(edges); n == 0 || edges[n-1].From != r.From || edges[n-1].To != r.To {
			edges = append(edges, model.GraphEdge{From: r.From, To: r.To, Guessed: true, Stale: d.staleEnd(r.From) || d.staleEnd(r.To)})
		}
		e := &edges[len(edges)-1]
		e.Types, e.FoundIn = appendNew(e.Types, r.Type), appendNew(e.FoundIn, r.FoundIn)
		if r.Via != "" {
			e.Via = appendNew(e.Via, r.Via)
		}
		e.Guessed = e.Guessed && !sure(r.Origin)
		e.Stale = e.Stale || r.Status == "stale" || r.Status == "disputed" || slices.ContainsFunc(r.Evidence, d.staleEvidence)
	}
	for i := range edges {
		slices.Sort(edges[i].FoundIn)
		slices.Sort(edges[i].Via)
	}
	return edges
}

// nodes is the named apps and every end of the edges, by name.
func (d doubts) nodes(named []string, edges []model.GraphEdge, roles []model.Role) []model.GraphNode {
	names := map[string]bool{}
	for _, name := range named {
		names[name] = true
	}
	for _, e := range edges {
		names[e.From], names[e.To] = true, true
	}
	nodes := []model.GraphNode{}
	for _, name := range slices.Sorted(maps.Keys(names)) {
		n := model.GraphNode{Name: name}
		if app, ok := d.apps[name]; ok {
			n.External, n.NotRecorded, n.Placement = app.Repo == "", Gaps(app, roles), app.Placement
		} else {
			n.Missing = true
		}
		nodes = append(nodes, n)
	}
	return nodes
}

// sharesRepos says whether two apps are in one repo, between which the code shows no calls.
func sharesRepos(apps []model.App) bool {
	seen := map[string]bool{}
	for _, a := range apps {
		if a.Repo != "" && seen[a.Repo] {
			return true
		}
		seen[a.Repo] = true
	}
	return false
}

// GraphView answers with a *GraphView of every app, or of the named one and its neighbours, or with a
// *NotFound. Hubs are collapsed only in the view of every app, and not when full.
func (x *Index) GraphView(app string, full bool) (out any, err error) {
	err = x.Snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		slug := ""
		if app != "" {
			var ok bool
			if slug, ok = names.Resolve(app); !ok {
				out, err = x.NotFound(app, names)
				return err
			}
		}
		ws := repo.TryReadWorkspace(x.ContextDir)
		rows, err := x.links(names, ws, slug, "both")
		if err != nil {
			return err
		}
		apps, err := x.Apps()
		if err != nil {
			return err
		}
		warnings, err := x.linkWarnings(slug)
		if err != nil {
			return err
		}
		coverage, err := x.coverage()
		if err != nil {
			return err
		}
		d := doubts{apps: make(map[string]model.App, len(apps)), dirs: repo.RepoDirs(x.ContextDir), staleRepos: coverage.StaleRepos}
		for _, a := range apps {
			d.apps[a.Name] = a
		}
		named := []string{slug}
		if slug == "" {
			named = names.slugs
			if sharesRepos(apps) {
				warnings = append(warnings, sharedRepoWarning)
			}
		}
		roles, gapWarnings := gapRoles(ws)
		edges := d.edges(rows)
		view := &model.GraphView{Nodes: d.nodes(named, edges, roles), Edges: edges, Warnings: append(warnings, gapWarnings...), Coverage: coverage}
		if slug == "" && !full {
			view.Edges, view.Hubs = collapse(view.Edges)
		}
		out = view
		return nil
	})
	return out, err
}
