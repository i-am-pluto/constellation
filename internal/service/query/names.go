package query

import (
	"cmp"
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"unicode"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// Turns what someone typed into an app slug, or into suggestions.

const (
	maxSuggestions   = 5
	substringScore   = 100
	sharedTokenScore = 10
)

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
	slugs, err := x.Slugs()
	if err != nil {
		return n, err
	}
	n.slugs = slugs
	for _, slug := range slugs {
		n.known[slug] = []string{slug}
	}
	aliases, err := x.Aliases()
	for _, a := range aliases {
		n.known[a.Slug] = append(n.known[a.Slug], a.Alias)
		n.aliases[a.Alias] = append(n.aliases[a.Alias], a.Slug)
	}
	return n, err
}

// notes is the caveats attached to every answer.
func (x *Index) notes() ([]string, error) {
	notes := []string{}
	badFiles, err := x.BrokenFiles()
	if err != nil {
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

// brokenAppFile is the path of the app file `name` would be in, when that file could not be used.
func (x *Index) brokenAppFile(name string) (string, error) {
	file := model.AppsDir + "/" + normalize(name) + model.MarkdownExt
	broken, err := x.HasProblem(file)
	if !broken || err != nil {
		return "", err
	}
	return filepath.Join(x.ContextDir, file), nil
}

func (x *Index) notFound(asked string, names AppNames) (*model.NotFound, error) {
	out := &model.NotFound{Asked: asked, Reason: model.ReasonUnknownApp, Suggestions: names.Suggest(asked)}
	var err error
	if out.File, err = x.brokenAppFile(asked); err != nil {
		return nil, err
	}
	if out.File != "" {
		out.Reason = model.ReasonFileBroken
	}
	if len(out.Suggestions) == 0 {
		out.Apps = names.slugs
	}
	out.Notes, err = x.notes()
	return out, err
}
