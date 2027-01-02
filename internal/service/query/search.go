package query

import (
	"path"
	"path/filepath"
	"strings"
	"unicode"
	"unicode/utf8"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/indexdb"
	"constellation/internal/store/repo"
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

// hit points at the file behind a document.
func (x *Index) hit(d model.SearchDoc, words []string) model.Hit {
	// The whole body is redacted: a cut can remove what marks the rest as a secret.
	out := model.Hit{Kind: d.Kind, Ref: d.Ref, Title: d.Title, Snippet: snippet(shared.Redact(d.Body), words)}
	switch d.Kind {
	case "app":
		out.Path = filepath.Join(x.ContextDir, model.AppsDir, d.Ref+model.MarkdownExt)
	case "decision", "task", "environment":
		out.Path = filepath.Join(x.ContextDir, d.Ref)
		if d.Kind == "task" {
			out.ID = strings.TrimSuffix(path.Base(d.Ref), model.MarkdownExt)
		}
	default:
		if item := repo.FindItem(x.ContextDir, d.Kind, d.Ref); item != nil {
			out.Path = item.Path
		}
	}
	return out
}

func (x *Index) findHits(query string) (hits []model.Hit, truncated bool, err error) {
	words := strings.Fields(strings.ReplaceAll(query, "\x00", " "))
	hits = []model.Hit{}
	if len(words) == 0 {
		return hits, false, nil
	}
	docs, err := x.SearchDocs(words)
	for _, d := range docs[:min(len(docs), indexdb.MaxHits)] {
		hits = append(hits, x.hit(d, words))
	}
	return hits, len(docs) > indexdb.MaxHits, err
}

func (x *Index) Search(query string) (out model.SearchAnswer, err error) {
	err = x.Snapshot(func() error {
		if out.Hits, out.Truncated, err = x.findHits(query); err != nil {
			return err
		}
		out.Warnings, err = x.warnings()
		return err
	})
	return out, err
}
