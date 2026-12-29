package index

import (
	"cmp"
	"database/sql"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"unicode"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

// Turns what someone typed into an app slug, or into suggestions.

const (
	maxSuggestions   = 5
	substringScore   = 100
	sharedTokenScore = 10
)

type NotFound struct {
	Found       bool     `json:"found"`
	Asked       string   `json:"asked"`
	Suggestions []string `json:"suggestions"`
	Notes       []string `json:"notes"`
}

type AppNames struct {
	slugs []string
	// Every slug with all the names it answers to.
	known   map[string][]string
	aliases map[string][]string
}

func normalize(name string) string { return strings.ToLower(strings.TrimSpace(name)) }

// Resolve is case-insensitive: slug first, then an alias only one app has.
func (n AppNames) Resolve(name string) (string, bool) {
	key := normalize(name)
	if _, ok := n.known[key]; ok {
		return key, true
	}
	if slugs := n.aliases[key]; len(slugs) == 1 {
		return slugs[0], true
	}
	return "", false
}

func trigrams(text string) map[string]bool {
	runes := []rune(text)
	out := map[string]bool{}
	for i := 0; i+3 <= len(runes); i++ {
		out[string(runes[i:i+3])] = true
	}
	return out
}

func tokens(text string) []string {
	return strings.FieldsFunc(text, func(r rune) bool { return unicode.IsSpace(r) || r == '.' || r == '_' || r == '-' })
}

// likeness is how alike two names are; 0 when they share no substring of three characters and no token.
func likeness(asked, name string) int {
	if strings.Contains(asked, name) || strings.Contains(name, asked) {
		return substringScore
	}
	nameTokens := map[string]bool{}
	for _, t := range tokens(name) {
		nameTokens[t] = true
	}
	score := 0
	for _, t := range tokens(asked) {
		if nameTokens[t] {
			score += sharedTokenScore
		}
	}
	nameTrigrams := trigrams(name)
	for g := range trigrams(asked) {
		if nameTrigrams[g] {
			score++
		}
	}
	return score
}

// Suggest is the closest slugs to a name that did not resolve.
func (n AppNames) Suggest(asked string) []string {
	out := []string{}
	key := normalize(asked)
	if key == "" {
		return out
	}
	type candidate struct {
		slug  string
		score int
	}
	var candidates []candidate
	for _, slug := range n.slugs {
		best := 0
		for _, name := range n.known[slug] {
			best = max(best, likeness(key, name))
		}
		if best > 0 {
			candidates = append(candidates, candidate{slug, best})
		}
	}
	slices.SortStableFunc(candidates, func(a, b candidate) int { return cmp.Compare(b.score, a.score) })
	for _, c := range candidates[:min(maxSuggestions, len(candidates))] {
		out = append(out, c.slug)
	}
	return out
}

func (x *Index) AppNames() (AppNames, error) {
	n := AppNames{known: map[string][]string{}, aliases: map[string][]string{}}
	err := x.rows("SELECT slug FROM apps ORDER BY slug", func(r *sql.Rows) error {
		var slug string
		err := r.Scan(&slug)
		n.slugs = append(n.slugs, slug)
		n.known[slug] = []string{slug}
		return err
	})
	if err != nil {
		return n, err
	}
	err = x.rows("SELECT alias, slug FROM aliases", func(r *sql.Rows) error {
		var alias, slug string
		err := r.Scan(&alias, &slug)
		n.known[slug] = append(n.known[slug], alias)
		n.aliases[alias] = append(n.aliases[alias], slug)
		return err
	})
	return n, err
}

// notes is the caveats attached to every answer.
func (x *Index) notes() ([]string, error) {
	notes := []string{}
	var badFiles int
	if err := x.db.QueryRow("SELECT COUNT(DISTINCT file) FROM problems").Scan(&badFiles); err != nil {
		return nil, err
	}
	if badFiles > 0 {
		notes = append(notes, fmt.Sprintf("%d files have errors; run %s check", badFiles, shared.CLIName))
	}
	indexed, err := x.GraphIndexedAt()
	if indexed == "" {
		notes = append(notes, "code graph never indexed; run "+shared.CLIName+" graph index")
	}
	return notes, err
}

func (x *Index) notFound(asked string, names AppNames) (*NotFound, error) {
	notes, err := x.notes()
	return &NotFound{Asked: asked, Suggestions: names.Suggest(asked), Notes: notes}, err
}

// storedApps reads the apps a query over `data` selects.
func (x *Index) storedApps(query string, args ...any) (apps []repo.App, err error) {
	err = x.rows(query, func(r *sql.Rows) error {
		var data string
		if err := r.Scan(&data); err != nil {
			return err
		}
		var app repo.App
		err := json.Unmarshal([]byte(data), &app)
		apps = append(apps, app)
		return err
	}, args...)
	return apps, err
}

// storedApp takes a slug that AppNames resolved.
func (x *Index) storedApp(slug string) (repo.App, error) {
	apps, err := x.storedApps("SELECT data FROM apps WHERE slug = ?", slug)
	if err != nil || len(apps) == 0 {
		return repo.App{}, cmp.Or(err, sql.ErrNoRows)
	}
	return apps[0], nil
}
