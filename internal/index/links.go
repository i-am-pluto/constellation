package index

import (
	"cmp"
	"database/sql"
	"encoding/json"
	"slices"

	"constellation/internal/repo"
)

// LinkRow is one link between two apps, written in a file or found in the code.
type LinkRow struct {
	From    string `json:"from"`
	To      string `json:"to"`
	FoundIn string `json:"origin"`
	Type    string `json:"type"`
	repo.Origin
	repo.Attachments
	Via string `json:"via,omitempty"`
}

type LinkAnswer struct {
	Found bool              `json:"found"`
	App   string            `json:"app"`
	Links []LinkRow         `json:"links"`
	Notes []string          `json:"notes"`
	Repos map[string]string `json:"repos"`
}

const sharedRepoNote = "calls between apps in the same repo are not detected in the code"

// linkSet collects the links of one app. A link may name its target by alias,
// so both ends are resolved before they are compared.
type linkSet struct {
	names          AppNames
	app, direction string
	rows           []LinkRow
	// stated is the rows written in files, by their ends and type.
	stated map[[3]string][]int
}

func (s *linkSet) canonical(end string) string {
	if slug, ok := s.names.Resolve(end); ok {
		return slug
	}
	return end
}

func (s *linkSet) wanted(from, to string) bool {
	return (s.direction != "in" && from == s.app) || (s.direction != "out" && to == s.app)
}

func (s *linkSet) addStated(from, to string, link repo.Link) {
	if to = s.canonical(to); !s.wanted(from, to) {
		return
	}
	key := [3]string{from, to, link.Type}
	s.stated[key] = append(s.stated[key], len(s.rows))
	s.rows = append(s.rows, LinkRow{from, to, "file", link.Type, link.Origin, link.Attachments, link.Via})
}

// addFound adds the evidence of a code link to the row a file already states; any other becomes its own row.
func (s *linkSet) addFound(link GraphLink) {
	from, to := s.canonical(link.Src), s.canonical(link.Dst)
	if !s.wanted(from, to) {
		return
	}
	at, ok := s.stated[[3]string{from, to, link.Type}]
	if !ok {
		s.rows = append(s.rows, LinkRow{
			From: from, To: to, FoundIn: "graph", Type: link.Type, Via: link.Via,
			Origin:      repo.Origin{By: "scanner", Status: "current", Evidence: link.Evidence},
			Attachments: repo.Attachments{Skills: []repo.Entry{}},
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
	return x.rows("SELECT src, dst, data FROM links", func(r *sql.Rows) error {
		var src, dst, data string
		if err := r.Scan(&src, &dst, &data); err != nil {
			return err
		}
		var link repo.Link
		err := json.Unmarshal([]byte(data), &link)
		set.addStated(src, dst, link)
		return err
	})
}

// links merges the links written in files with those found in code.
func (x *Index) links(names AppNames, app, direction string) ([]LinkRow, error) {
	set := &linkSet{names: names, app: app, direction: direction, rows: []LinkRow{}, stated: map[[3]string][]int{}}
	if err := x.addStatedLinks(set); err != nil {
		return nil, err
	}
	found, err := x.graphLinks()
	if err != nil {
		return nil, err
	}
	for _, link := range found {
		set.addFound(link)
	}
	slices.SortStableFunc(set.rows, func(a, b LinkRow) int {
		return cmp.Or(cmp.Compare(a.From, b.From), cmp.Compare(a.To, b.To), cmp.Compare(a.Type, b.Type), cmp.Compare(a.Via, b.Via))
	})
	return set.rows, nil
}

// linkNotes is what an answer about an app's links may be missing.
func (x *Index) linkNotes(app string) ([]string, error) {
	notes, err := x.notes()
	if err != nil {
		return nil, err
	}
	var shares int
	err = x.db.QueryRow("SELECT COUNT(*) FROM apps a JOIN apps b ON a.repo = b.repo AND a.slug <> b.slug WHERE a.slug = ?", app).Scan(&shares)
	if shares > 0 {
		notes = append(notes, sharedRepoNote)
	}
	return notes, err
}

// Links answers with a *LinkAnswer or a *NotFound.
func (x *Index) Links(name, direction string) (out any, err error) {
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
		links, err := x.links(names, app, direction)
		if err != nil {
			return err
		}
		notes, err := x.linkNotes(app)
		var evidence []repo.Evidence
		for _, l := range links {
			evidence = append(evidence, l.Evidence...)
		}
		out = &LinkAnswer{true, app, links, notes, x.citedRepoDirs(evidence)}
		return err
	})
	return out, err
}
