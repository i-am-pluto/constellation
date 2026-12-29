package query

import (
	"strings"
	"unicode"
	"unicode/utf8"

	"constellation/internal/model"
)

const (
	snippetLead   = 60
	snippetLength = 160
)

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

func (x *Index) findHits(query string) ([]model.Hit, error) {
	words := strings.Fields(strings.ReplaceAll(query, "\x00", " "))
	hits := []model.Hit{}
	if len(words) == 0 {
		return hits, nil
	}
	docs, err := x.SearchDocs(words)
	for _, d := range docs {
		hits = append(hits, model.Hit{Kind: d.Kind, Ref: d.Ref, Title: d.Title, Snippet: snippet(d.Body, words)})
	}
	return hits, err
}

func (x *Index) Search(query string) (out model.SearchAnswer, err error) {
	err = x.Snapshot(func() error {
		if out.Hits, err = x.findHits(query); err != nil {
			return err
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}
