package repo

import (
	"fmt"
	"math"
	"path"
	"slices"
	"strings"

	"constellation/internal/model"
)

func fail(field, reason string) {
	panic(parseError{fmt.Errorf("%s: %s", field, reason)})
}

func check(err error) {
	if err != nil {
		panic(parseError{err})
	}
}

func catch(err *error) {
	if r := recover(); r != nil {
		p, ok := r.(parseError)
		if !ok {
			panic(r)
		}
		*err = p.err
	}
}

func readMap(value any, field string) map[string]any {
	m, ok := value.(map[string]any)
	if !ok {
		fail(field, "must be a map")
	}
	return m
}

func readList[T any](value any, field string, item func(any, string) T) []T {
	if value == nil {
		return []T{}
	}
	list, ok := value.([]any)
	if !ok {
		fail(field, "must be a list")
	}
	out := make([]T, len(list))
	for i, v := range list {
		out[i] = item(v, fmt.Sprintf("%s[%d]", field, i))
	}
	return out
}

func readString(value any, field string) string {
	s, ok := value.(string)
	if !ok || s == "" {
		if value == nil {
			fail(field, "is required")
		}
		fail(field, "must be a non-empty string")
	}
	return s
}

func readInteger(value any, field string) int {
	switch n := value.(type) {
	case int:
		return n
	case int64:
		return int(n)
	case float64:
		if n == math.Trunc(n) {
			return int(n)
		}
	}
	fail(field, "must be a whole number")
	return 0
}

func readNumber(value any, field string) float64 {
	switch n := value.(type) {
	case int:
		return float64(n)
	case int64:
		return float64(n)
	case uint64:
		return float64(n)
	case float64:
		return n
	}
	fail(field, "must be a number")
	return 0
}

func readOneOf(value any, field string, allowed []string) string {
	s, ok := value.(string)
	if !ok || !slices.Contains(allowed, s) {
		fail(field, "must be one of "+strings.Join(allowed, ", "))
	}
	return s
}

// optional reads `raw[key]` only when it has a value.
func optional[T any](raw map[string]any, key, prefix string, read func(any, string) T, into *T) {
	if v := raw[key]; v != nil {
		*into = read(v, prefix+key)
	}
}

func parseEntry(kind string) func(any, string) model.Entry {
	return func(value any, field string) model.Entry {
		raw := readMap(value, field)
		name := readString(raw[kind], field+"."+kind)
		// It becomes a path segment in the context repo and in a harness.
		if !model.NamePattern.MatchString(name) {
			fail(field+"."+kind, "must match "+model.NamePattern.String())
		}
		entry := model.NewEntry(kind, readString(raw["do"], field+".do"), name, readString(raw["when"], field+".when"))
		if kind == "skill" {
			optional(raw, "repo", field+".", readString, &entry.Repo)
		}
		return entry
	}
}

// readAttachments reads the `skills`, `agents` and `plugins` lists, wherever they appear.
func readAttachments(raw map[string]any, field string) model.Attachments {
	lists := model.Attachments{Skills: []model.Entry{}}
	for _, kind := range model.Kinds {
		key := kind + "s"
		entries := readList(raw[key], field+"."+key, parseEntry(kind))
		if len(entries) > 0 {
			*lists.List(kind) = entries
		}
	}
	return lists
}

func parseDoc(value any, field string) model.Doc {
	raw := readMap(value, field)
	doc := model.Doc{Title: readString(raw["title"], field+".title")}
	optional(raw, "url", field+".", readString, &doc.URL)
	optional(raw, "path", field+".", readString, &doc.Path)
	return doc
}

func parseDeployment(value any, field string) map[string]any {
	raw := readMap(value, field)
	readString(raw["name"], field+".name")
	return raw
}

// ParseApp reads one `apps/<name>.md` file.
func ParseApp(file, text string) (app model.App, err error) {
	defer catch(&err)
	data, present, body, err := frontmatter(text)
	check(err)
	if !present {
		fail("frontmatter", "is required, between two --- lines")
	}
	raw := readMap(data, "frontmatter")
	name := readString(raw["name"], "name")
	if !model.NamePattern.MatchString(name) {
		fail("name", "must match "+model.NamePattern.String())
	}
	if fileName := strings.TrimSuffix(path.Base(file), model.MarkdownExt); name != fileName {
		fail("name", fmt.Sprintf("must equal the file name %q", fileName))
	}
	app = model.App{
		Name:          name,
		Aliases:       readList(raw["aliases"], "aliases", readString),
		Owners:        readList(raw["owners"], "owners", readString),
		Docs:          readList(raw["docs"], "docs", parseDoc),
		Deployments:   readList(raw["deployments"], "deployments", parseDeployment),
		Placement:     parsePlacement(raw["placement"]),
		Links:         readList(raw["links"], "links", parseLink),
		Connections:   readList(raw["connections"], "connections", parseConnection),
		Facts:         readList(raw["facts"], "facts", parseFact),
		Body:          body,
		NotApplicable: parseNotApplicable(raw["not_applicable"], "not_applicable"),
	}
	optional(raw, "repo", "", readString, &app.Repo)
	if v := raw["path"]; v != nil {
		p := readString(v, "path")
		app.Path = &p
	}
	optional(raw, "description", "", readString, &app.Description)
	return app, nil
}
