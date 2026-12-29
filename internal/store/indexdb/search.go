package indexdb

import (
	"database/sql"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"constellation/internal/model"
)

// MaxHits is how many documents a search lists.
const MaxHits = 20

// One more than is listed, so that a longer list is known to be cut.
var limit = " LIMIT " + strconv.Itoa(MaxHits+1)

const (
	// The trigram index cannot MATCH anything shorter.
	minMatchLength = 3
	selectDocs     = "SELECT ref, kind, title, body FROM docs_fts WHERE "
	likeEscape     = `ESCAPE '\'`
)

// SearchDocs is the best documents holding every word, at most one more than MaxHits.
func (d *DB) SearchDocs(words []string) (docs []model.SearchDoc, err error) {
	build := matchQuery
	if slices.ContainsFunc(words, func(w string) bool { return utf8.RuneCountInString(w) < minMatchLength }) {
		build = likeQuery
	}
	statement, args := build(words)
	err = d.rows(statement, func(r *sql.Rows) error {
		var doc model.SearchDoc
		err := r.Scan(&doc.Ref, &doc.Kind, &doc.Title, &doc.Body)
		docs = append(docs, doc)
		return err
	}, args...)
	return docs, err
}

// matchQuery ranks by relevance with the trigram index, the title weighted over the body.
func matchQuery(words []string) (string, []any) {
	quoted := make([]string, len(words))
	for i, w := range words {
		quoted[i] = `"` + strings.ReplaceAll(w, `"`, `""`) + `"`
	}
	statement := selectDocs + "docs_fts MATCH ? ORDER BY bm25(docs_fts, 0, 0, 10, 1), ref" + limit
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
	statement := selectDocs + strings.Join(where, " AND ") + " ORDER BY (title LIKE ? " + likeEscape + ") DESC, ref" + limit
	return statement, append(args, args[0])
}
