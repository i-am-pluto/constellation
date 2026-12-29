package index

import (
	"slices"
	"strings"

	"constellation/internal/repo"
)

type HowEntry struct {
	repo.LocatedEntry
	Source string `json:"source"`
}

type HowLists struct {
	Skills  []HowEntry `json:"skills"`
	Agents  []HowEntry `json:"agents,omitempty"`
	Plugins []HowEntry `json:"plugins,omitempty"`
}

// Match is one edge behind a role or a linked app, with the skills to read first.
type Match struct {
	Edge string `json:"edge"`
	// Connection matches.
	Role string `json:"role,omitempty"`
	Use  string `json:"use,omitempty"`
	// Link matches.
	From    string `json:"from,omitempty"`
	To      string `json:"to,omitempty"`
	FoundIn string `json:"origin,omitempty"`
	Type    string `json:"type,omitempty"`
	repo.Origin
	Read            []string       `json:"read,omitzero"`
	Kind            string         `json:"kind,omitempty"`
	Info            any            `json:"info,omitempty"`
	Auth            string         `json:"auth,omitempty"`
	On              string         `json:"on,omitempty"`
	RoleDescription string         `json:"role_description,omitempty"`
	Connector       map[string]any `json:"connector,omitempty"`
	Via             string         `json:"via,omitempty"`
	HowLists
}

type How struct {
	Found   bool              `json:"found"`
	App     string            `json:"app"`
	Asked   string            `json:"asked"`
	Matches []Match           `json:"matches"`
	Notes   []string          `json:"notes"`
	Repos   map[string]string `json:"repos"`
}

type NoMatch struct {
	Found bool     `json:"found"`
	App   string   `json:"app"`
	Asked string   `json:"asked"`
	Roles []string `json:"roles"`
	Links []string `json:"links"`
	Notes []string `json:"notes"`
}

const brokenWorkspaceNote = "workspace.yml cannot be read: what connectors and roles list is missing"

type source struct {
	name  string
	lists repo.Attachments
}

// resolveLists takes them in order: a later, more general list does not repeat what is already listed for the same job.
func resolveLists(contextDir string, sources ...source) HowLists {
	out := HowLists{Skills: []HowEntry{}}
	for _, kind := range repo.Kinds {
		listed := map[[2]string]bool{}
		var entries []HowEntry
		for _, from := range sources {
			all := *from.lists.List(kind)
			for _, e := range all {
				if !listed[[2]string{e.Name(kind), e.Do}] {
					entries = append(entries, HowEntry{repo.LocateEntry(contextDir, kind, e), from.name})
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

func connectionMatch(contextDir string, c repo.Connection, ws *repo.Workspace) Match {
	m := Match{Edge: "connection", Role: c.Role, Use: c.Use, Read: c.Read, Kind: c.Kind, Info: c.Info, Auth: c.Auth, On: c.On, Origin: c.Origin}
	sources := []source{{"edge", c.Attachments}}
	if ws != nil {
		if connector, ok := ws.Connectors[c.Use]; ok {
			details := map[string]any{}
			for k, v := range connector.Details {
				if k != "legacy" {
					details[k] = v
				}
			}
			m.Connector = details
			sources = append(sources, source{"connector", connector.Attachments})
		}
		for _, role := range repo.ConnectionRoles(*ws) {
			if role.Name == c.Role {
				m.RoleDescription = role.Description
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
	err = x.snapshot(func() error {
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
	stored, err := x.storedApp(app)
	if err != nil {
		return nil, err
	}
	links, err := x.links(names, app, "out")
	if err != nil {
		return nil, err
	}
	// A link may point at something that is not an app file, so the text itself is compared without case too.
	linked := target
	if slug, ok := names.Resolve(target); ok {
		linked = slug
	}
	ws := repo.TryReadWorkspace(x.ContextDir)
	matches := append(x.connectionMatches(stored, target, ws), x.linkMatches(links, linked)...)
	notes, err := x.linkNotes(app)
	if ws == nil {
		notes = append(notes, brokenWorkspaceNote)
	}
	if len(matches) == 0 {
		return &NoMatch{false, app, target, rolesOf(stored), targetsOf(links), notes}, err
	}
	var evidence []repo.Evidence
	for _, m := range matches {
		evidence = append(evidence, m.Evidence...)
	}
	return &How{true, app, target, matches, notes, x.citedRepoDirs(evidence)}, err
}

func (x *Index) connectionMatches(app repo.App, role string, ws *repo.Workspace) []Match {
	matches := []Match{}
	for _, c := range app.Connections {
		if strings.EqualFold(c.Role, role) {
			matches = append(matches, connectionMatch(x.ContextDir, c, ws))
		}
	}
	return matches
}

func (x *Index) linkMatches(links []LinkRow, to string) []Match {
	var matches []Match
	for _, l := range links {
		if strings.EqualFold(l.To, to) {
			matches = append(matches, Match{
				Edge: "link", From: l.From, To: l.To, FoundIn: l.FoundIn, Type: l.Type, Via: l.Via, Origin: l.Origin,
				HowLists: resolveLists(x.ContextDir, source{"edge", l.Attachments}),
			})
		}
	}
	return matches
}

func rolesOf(app repo.App) []string {
	roles := []string{}
	for _, c := range app.Connections {
		roles = append(roles, c.Role)
	}
	return unique(roles)
}

func targetsOf(links []LinkRow) []string {
	targets := []string{}
	for _, l := range links {
		targets = append(targets, l.To)
	}
	return unique(targets)
}
