package query

import (
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

const brokenWorkspaceWarning = "workspace.yml cannot be read: what connectors and roles list is missing"

// resolveLists takes them in order: a later, more general list does not repeat what is already listed for the same job.
func resolveLists(contextDir string, dirs map[string]string, sources ...source) model.HowLists {
	out := model.HowLists{}
	for _, kind := range model.Kinds {
		listed := map[[3]string]bool{}
		var entries []model.HowEntry
		for _, from := range sources {
			all := *from.lists.List(kind)
			for _, e := range all {
				if !listed[e.Key(kind)] {
					entries = append(entries, model.HowEntry{LocatedEntry: repo.LocateEntry(contextDir, dirs, kind, e), ListedOn: from.name})
				}
			}
			for _, e := range all {
				listed[e.Key(kind)] = true
			}
		}
		if len(entries) == 0 {
			continue
		}
		switch kind {
		case "skill":
			out.Skills = entries
		case "agent":
			out.Agents = entries
		default:
			out.Plugins = entries
		}
	}
	return out
}

// brief leaves out what says nothing when deciding how to reach something.
func brief(o model.Origin) model.Origin {
	if o.Status == "current" {
		o.Status = ""
	}
	return o
}

func connectionMatch(contextDir string, dirs map[string]string, c model.Connection, ws *model.Workspace) model.Match {
	m := model.Match{Role: c.Role, Connector: c.Connector, ReadOnlyCommands: c.ReadOnlyCommands, Kind: c.Kind, Info: c.Info, Auth: c.Auth, On: c.On, Where: c.Where, Origin: brief(c.Origin)}
	sources := []source{{model.ListedOnApp, c.Attachments}}
	if ws != nil {
		if connector, ok := ws.Connectors[c.Connector]; ok {
			details := map[string]any{}
			for k, v := range connector.Details {
				if !isResidue(k) {
					details[k] = v
				}
			}
			m.ConnectorInfo = details
			sources = append(sources, source{model.ListedOnConnector, connector.Attachments})
		}
		for _, role := range repo.ConnectionRoles(*ws) {
			if role.Name == c.Role {
				m.RoleDescription = role.Description
				sources = append(sources, source{model.ListedOnRole, role.Attachments})
				break
			}
		}
	}
	m.HowLists = resolveLists(contextDir, dirs, sources...)
	return m
}

func unique(values []string) []string {
	out := []string{}
	for _, v := range values {
		if !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	return out
}

// How says how an app reaches a role or another app: a *How, a *NoMatch or a *NotFound.
func (x *Index) How(name, target string) (out any, err error) {
	err = x.Snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		app, ok := names.Resolve(name)
		if !ok {
			out, err = x.NotFound(name, names)
			return err
		}
		out, err = x.reach(names, app, target)
		return err
	})
	return out, err
}

// reach is a *How, or a *NoMatch naming what the app does have.
func (x *Index) reach(names AppNames, app, target string) (any, error) {
	stored, err := x.App(app)
	if err != nil {
		return nil, err
	}
	dirs := repo.RepoDirs(x.ContextDir)
	docsLeftOut := openable(&stored, dirs)
	var docs []model.Doc
	var deployments []map[string]any
	var placement *model.Placement
	var placementWarnings []string
	switch strings.ToLower(target) {
	case model.DocsRole:
		docs = stored.Docs
	case model.RuntimeRole:
		deployments = stored.Deployments
		placement, placementWarnings = placed(x.ContextDir, stored.Placement)
	}
	ws := repo.TryReadWorkspace(x.ContextDir)
	links, err := x.links(names, ws, app, "out")
	if err != nil {
		return nil, err
	}
	// A link may point at something that is not an app file, so the text itself is compared without case too.
	linked := target
	if slug, ok := names.Resolve(target); ok {
		linked = slug
	}
	linkMatches := x.linkMatches(dirs, links, linked, ws)
	connectionMatches := x.connectionMatches(dirs, stored, target, ws)
	warnings, err := x.linkWarnings(app)
	if err != nil {
		return nil, err
	}
	if len(connectionMatches)+len(linkMatches)+len(docs)+len(deployments) == 0 && placement == nil {
		miss := &model.NoMatch{Found: false, App: app, Asked: target, RecordedRoles: rolesOf(stored), LinkedApps: targetsOf(links), Warnings: warnings}
		if err := x.explain(miss, names, stored, ws); err != nil || miss.Reason != model.ReasonAppNotLinked {
			return miss, err
		}
		miss.Coverage, err = x.coverage()
		return miss, err
	}
	var evidence []model.Evidence
	for _, m := range slices.Concat(connectionMatches, linkMatches) {
		evidence = append(evidence, m.Evidence...)
	}
	if docs != nil {
		warnings = append(append(warnings, docsLeftOut...), docWarnings(stored.Repo, docs)...)
	}
	warnings = append(warnings, placementWarnings...)
	if placement != nil {
		evidence = append(evidence, placement.Evidence...)
	}
	out := &model.How{Found: true, App: app, Asked: target, Connections: connectionMatches, Links: linkMatches, Docs: docs, Deployments: deployments, Placement: placement,
		Warnings: warnings, Repos: x.citedRepoDirs(stored.Repo, evidence)}
	if len(linkMatches) > 0 {
		out.Coverage, err = x.coverage()
	}
	return out, err
}

func (x *Index) connectionMatches(dirs map[string]string, app model.App, role string, ws *model.Workspace) []model.Match {
	var matches []model.Match
	for _, c := range app.Connections {
		if strings.EqualFold(c.Role, role) {
			matches = append(matches, connectionMatch(x.ContextDir, dirs, c, ws))
		}
	}
	return matches
}

// linkMatch of a row that stands for a connection says all that the connection does.
func (x *Index) linkMatch(dirs map[string]string, l model.LinkRow, ws *model.Workspace) model.Match {
	var m model.Match
	if l.Connection != nil {
		m = connectionMatch(x.ContextDir, dirs, *l.Connection, ws)
	} else {
		m.HowLists = resolveLists(x.ContextDir, dirs, source{model.ListedOnApp, l.Attachments})
	}
	m.From, m.To, m.FoundIn, m.Type, m.Via, m.Origin = l.From, l.To, l.FoundIn, l.Type, l.Via, brief(l.Origin)
	m.Info, m.Auth, m.ReadOnlyCommands = l.Info, l.Auth, l.ReadOnlyCommands
	return m
}

func (x *Index) linkMatches(dirs map[string]string, links []model.LinkRow, to string, ws *model.Workspace) []model.Match {
	var matches []model.Match
	for _, l := range links {
		if strings.EqualFold(l.To, to) {
			matches = append(matches, x.linkMatch(dirs, l, ws))
		}
	}
	return matches
}

// isResidue: keys left by the import from the previous app say nothing to a reader.
func isResidue(key string) bool { return strings.HasPrefix(key, "legacy") }

func rolesOf(app model.App) []string { return unique(app.RecordedRoles()) }

func targetsOf(links []model.LinkRow) []string {
	targets := []string{}
	for _, l := range links {
		targets = append(targets, l.To)
	}
	return unique(targets)
}
