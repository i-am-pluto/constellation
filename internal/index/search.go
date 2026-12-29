package index

import (
	"database/sql"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	maxHits = "20"
	// The trigram index cannot MATCH anything shorter.
	minMatchLength = 3
	snippetLead    = 60
	snippetLength  = 160
	selectDocs     = "SELECT ref, kind, title, body FROM docs_fts WHERE "
	likeEscape     = `ESCAPE '\'`
)

type Hit struct {
	Kind    string `json:"kind"`
	Ref     string `json:"ref"`
	Title   string `json:"title"`
	Snippet string `json:"snippet"`
}

type SearchAnswer struct {
	Hits  []Hit    `json:"hits"`
	Notes []string `json:"notes"`
}

func snippet(body string, words []string) string {
	lower := strings.ToLower(body)
	first := 0
	for _, w := range words {
		if i := strings.Index(lower, strings.ToLower(w)); i >= 0 {
			first = utf8.RuneCountInString(lower[:i])
			break
		}
	}
	runes := []rune(body)
	start := min(max(0, first-snippetLead), len(runes))
	cut := string(runes[start:min(start+snippetLength, len(runes))])
	return strings.Join(strings.FieldsFunc(cut, unicode.IsSpace), " ")
}

// matchQuery ranks by relevance with the trigram index, the title weighted over the body.
func matchQuery(words []string) (string, []any) {
	quoted := make([]string, len(words))
	for i, w := range words {
		quoted[i] = `"` + strings.ReplaceAll(w, `"`, `""`) + `"`
	}
	statement := selectDocs + "docs_fts MATCH ? ORDER BY bm25(docs_fts, 0, 0, 10, 1), ref LIMIT " + maxHits
	return statement, []any{strings.Join(quoted, " ")}
}

// likeQuery is for short words: every word in the title or body, title matches of the first word first.
func likeQuery(words []string) (string, []any) {
	escape := strings.NewReplacer(`\`, `\\`, "%", `\%`, "_", `\_`)
	var where []string
	var args []any
	for _, w := range words {
		where = append(where, "(title LIKE ? "+likeEscape+" OR body LIKE ? "+likeEscape+")")
		pattern := "%" + escape.Replace(w) + "%"
		args = append(args, pattern, pattern)
	}
	statement := selectDocs + strings.Join(where, " AND ") + " ORDER BY (title LIKE ? " + likeEscape + ") DESC, ref LIMIT " + maxHits
	return statement, append(args, args[0])
}

func (x *Index) findHits(query string) ([]Hit, error) {
	words := strings.Fields(strings.ReplaceAll(query, "\x00", " "))
	hits := []Hit{}
	if len(words) == 0 {
		return hits, nil
	}
	build := matchQuery
	if slices.ContainsFunc(words, func(w string) bool { return utf8.RuneCountInString(w) < minMatchLength }) {
		build = likeQuery
	}
	statement, args := build(words)
	err := x.rows(statement, func(r *sql.Rows) error {
		var h Hit
		var body string
		err := r.Scan(&h.Ref, &h.Kind, &h.Title, &body)
		h.Snippet = snippet(body, words)
		hits = append(hits, h)
		return err
	}, args...)
	return hits, err
}

func (x *Index) Search(query string) (out SearchAnswer, err error) {
	err = x.snapshot(func() error {
		if out.Hits, err = x.findHits(query); err != nil {
			return err
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}
