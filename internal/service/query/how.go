package query

import (
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

const brokenWorkspaceNote = "workspace.yml cannot be read: what connectors and roles list is missing"

// resolveLists takes them in order: a later, more general list does not repeat what is already listed for the same job.
func resolveLists(contextDir string, sources ...source) model.HowLists {
	out := model.HowLists{Skills: []model.HowEntry{}}
	for _, kind := range model.Kinds {
		listed := map[[2]string]bool{}
		var entries []model.HowEntry
		for _, from := range sources {
			all := *from.lists.List(kind)
			for _, e := range all {
				if !listed[[2]string{e.Name(kind), e.Do}] {
					entries = append(entries, model.HowEntry{LocatedEntry: repo.LocateEntry(contextDir, kind, e), Source: from.name})
				}
			}
			for _, e := range all {
				listed[[2]string{e.Name(kind), e.Do}] = true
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

func connectionMatch(contextDir string, c model.Connection, ws *model.Workspace) model.Match {
	m := model.Match{Edge: "connection", Role: c.Role, Use: c.Use, Read: c.Read, Kind: c.Kind, Info: shared.RedactValue("", c.Info), Auth: c.Auth, On: c.On, Origin: c.Origin}
	sources := []source{{"edge", c.Attachments}}
	if ws != nil {
		if connector, ok := ws.Connectors[c.Use]; ok {
			details := map[string]any{}
			for k, v := range connector.Details {
				if !isResidue(k) {
					details[k] = shared.RedactValue(k, v)
				}
			}
			m.Connector = details
			sources = append(sources, source{"connector", connector.Attachments})
		}
		for _, role := range repo.ConnectionRoles(*ws) {
			if role.Name == c.Role {
				m.RoleDescription = shared.Redact(role.Description)
				sources = append(sources, source{"role", role.Attachments})
				break
			}
		}
	}
	m.HowLists = resolveLists(contextDir, sources...)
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
			out, err = x.notFound(name, names)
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
	linkMatches := x.linkMatches(links, linked)
	matches := append(x.connectionMatches(stored, target, ws), linkMatches...)
	notes, err := x.linkNotes(app)
	if err != nil {
		return nil, err
	}
	if len(matches) == 0 {
		miss := &model.NoMatch{Found: false, App: app, Asked: target, Roles: rolesOf(stored), Links: targetsOf(links), Notes: notes}
		if err := x.explain(miss, names, stored, ws); err != nil || miss.Reason != model.ReasonAppNotLinked {
			return miss, err
		}
		miss.Coverage, err = x.coverage()
		return miss, err
	}
	var evidence []model.Evidence
	for _, m := range matches {
		evidence = append(evidence, m.Evidence...)
	}
	out := &model.How{Found: true, App: app, Asked: target, Matches: matches, Notes: notes, Repos: x.citedRepoDirs(stored.Repo, evidence)}
	if len(linkMatches) > 0 {
		out.Coverage, err = x.coverage()
	}
	return out, err
}

func (x *Index) connectionMatches(app model.App, role string, ws *model.Workspace) []model.Match {
	matches := []model.Match{}
	for _, c := range app.Connections {
		if strings.EqualFold(c.Role, role) {
			matches = append(matches, connectionMatch(x.ContextDir, c, ws))
		}
	}
	return matches
}

func (x *Index) linkMatch(l model.LinkRow) model.Match {
	return model.Match{
		Edge: "link", From: l.From, To: l.To, FoundIn: l.FoundIn, Type: l.Type, Via: l.Via, Origin: l.Origin,
		Info: l.Info, Auth: l.Auth, Read: l.Read,
		HowLists: resolveLists(x.ContextDir, source{"edge", l.Attachments}),
	}
}

func (x *Index) linkMatches(links []model.LinkRow, to string) []model.Match {
	var matches []model.Match
	for _, l := range links {
		if strings.EqualFold(l.To, to) {
			matches = append(matches, x.linkMatch(l))
		}
	}
	return matches
}

// isResidue: keys left by the import from the previous app say nothing to a reader.
func isResidue(key string) bool { return strings.HasPrefix(key, "legacy") }

func rolesOf(app model.App) []string {
	roles := []string{}
	for _, c := range app.Connections {
		roles = append(roles, c.Role)
	}
	return unique(roles)
}

func targetsOf(links []model.LinkRow) []string {
	targets := []string{}
	for _, l := range links {
		targets = append(targets, l.To)
	}
	return unique(targets)
}
