package query

import (
	"cmp"
	"slices"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

const sharedRepoWarning = "calls between apps in the same repo are not detected in the code"

func (s *linkSet) canonical(end string) string {
	if slug, ok := s.names.Resolve(end); ok {
		return slug
	}
	return end
}

func (s *linkSet) wanted(from, to string) bool {
	return s.app == "" || (s.direction != "in" && from == s.app) || (s.direction != "out" && to == s.app)
}

func (s *linkSet) addStated(from, to string, link model.Link) {
	if to = s.canonical(to); !s.wanted(from, to) {
		return
	}
	key := [3]string{from, to, link.Type}
	s.stated[key] = append(s.stated[key], len(s.rows))
	s.rows = append(s.rows, model.LinkRow{From: from, To: to, FoundIn: model.FoundInContext, Type: link.Type, Origin: link.Origin, Attachments: link.Attachments, Via: link.Via, Call: link.Call})
}

// addConnection adds the link a connection stands for, also beside one the file states: each
// connection says its own way to call.
func (s *linkSet) addConnection(from, to string, c *model.Connection) {
	if to = s.canonical(to); from == to || !s.wanted(from, to) {
		return
	}
	key := [3]string{from, to, model.DefaultLinkType}
	// After any row the file states, so evidence found in code goes to that one.
	s.stated[key] = append(s.stated[key], len(s.rows))
	s.rows = append(s.rows, model.LinkRow{
		From: from, To: to, FoundIn: model.FoundInContext, Type: model.DefaultLinkType, Via: c.Role + " connection", Origin: c.Origin,
		Attachments: c.Attachments, Connection: c, Where: c.Where, Call: model.Call{Info: c.Info, Auth: c.Auth, ReadOnlyCommands: c.ReadOnlyCommands},
	})
}

// addFound adds the evidence of a code link to the row a file already states; any other becomes its own row.
func (s *linkSet) addFound(link model.GraphLink) {
	from, to := s.canonical(link.Src), s.canonical(link.Dst)
	if !s.wanted(from, to) {
		return
	}
	at, ok := s.stated[[3]string{from, to, link.Type}]
	if !ok {
		s.rows = append(s.rows, model.LinkRow{
			From: from, To: to, FoundIn: model.FoundInCode, Type: link.Type, Via: link.Via,
			Origin: model.Origin{By: "scanner", Status: "current", Evidence: link.Evidence},
		})
		return
	}
	row := &s.rows[at[0]]
	if i := slices.IndexFunc(at, func(i int) bool { return s.rows[i].Via == link.Via }); i >= 0 {
		row = &s.rows[at[i]]
	}
	for _, e := range link.Evidence {
		if !slices.ContainsFunc(row.Evidence, e.Same) {
			row.Evidence = append(row.Evidence, e)
		}
	}
}

func (x *Index) addStatedLinks(set *linkSet) error {
	stated, err := x.StatedLinks()
	for _, l := range stated {
		set.addStated(l.Src, l.Dst, l.Link)
	}
	return err
}

// addConnectionLinks: a connector may name the app behind it, so using it is calling that app.
func (x *Index) addConnectionLinks(set *linkSet, ws *model.Workspace) error {
	if ws == nil {
		return nil
	}
	apps, err := x.Apps()
	for _, a := range apps {
		for i := range a.Connections {
			c := &a.Connections[i]
			if to, _ := ws.Connectors[c.Connector].Details["app"].(string); to != "" {
				set.addConnection(a.Name, to, c)
			}
		}
	}
	return err
}

// links merges the links written in files with those found in code; app "" means every link.
func (x *Index) links(names AppNames, ws *model.Workspace, app, direction string) ([]model.LinkRow, error) {
	set := &linkSet{names: names, app: app, direction: direction, rows: []model.LinkRow{}, stated: map[[3]string][]int{}}
	if err := x.addStatedLinks(set); err != nil {
		return nil, err
	}
	if err := x.addConnectionLinks(set, ws); err != nil {
		return nil, err
	}
	found, err := x.GraphLinks()
	if err != nil {
		return nil, err
	}
	for _, link := range found {
		set.addFound(link)
	}
	slices.SortStableFunc(set.rows, func(a, b model.LinkRow) int {
		return cmp.Or(cmp.Compare(a.From, b.From), cmp.Compare(a.To, b.To), cmp.Compare(a.Type, b.Type), cmp.Compare(a.Via, b.Via))
	})
	return set.rows, nil
}

// linkWarnings is what an answer about an app's links may be missing.
func (x *Index) linkWarnings(app string) ([]string, error) {
	notes, err := x.warnings()
	if err != nil {
		return nil, err
	}
	shares, err := x.SharesRepo(app)
	if shares {
		notes = append(notes, sharedRepoWarning)
	}
	if repo.TryReadWorkspace(x.ContextDir) == nil {
		notes = append(notes, brokenWorkspaceWarning)
	}
	return notes, err
}

// Links answers with a *LinkAnswer or a *NotFound.
func (x *Index) Links(name, direction string) (out any, err error) {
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
		links, err := x.links(names, repo.TryReadWorkspace(x.ContextDir), app, direction)
		if err != nil {
			return err
		}
		warnings, err := x.linkWarnings(app)
		if err != nil {
			return err
		}
		var evidence []model.Evidence
		for _, l := range links {
			evidence = append(evidence, l.Evidence...)
		}
		coverage, err := x.coverage()
		out = &model.LinkAnswer{Found: true, App: app, Links: links, Warnings: warnings, Repos: x.citedRepoDirs("", evidence), Coverage: coverage}
		return err
	})
	return out, err
}
