package repo

import (
	"fmt"
	"math"
	"path"
	"regexp"
	"slices"
	"strings"

	"constellation/internal/model"
	"go.yaml.in/yaml/v3"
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
		return model.NewEntry(kind, readString(raw["do"], field+".do"), name, readString(raw["when"], field+".when"))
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

func parseEvidence(value any, field string) model.Evidence {
	raw := readMap(value, field)
	evidence := model.Evidence{Repo: readString(raw["repo"], field+".repo"), Path: readString(raw["path"], field+".path")}
	if v := raw["line"]; v != nil {
		line := readInteger(v, field+".line")
		evidence.Line = &line
	}
	optional(raw, "hash", field+".", readString, &evidence.Hash)
	return evidence
}

func parseOrigin(raw map[string]any, prefix string) model.Origin {
	origin := model.Origin{By: "person", Status: "current"}
	if v := raw["by"]; v != nil {
		origin.By = readOneOf(v, prefix+"by", model.Authors)
	}
	if v := raw["status"]; v != nil {
		origin.Status = readOneOf(v, prefix+"status", model.ClaimStatuses)
	}
	origin.Evidence = readList(raw["evidence"], prefix+"evidence", parseEvidence)
	if v := raw["confidence"]; v != nil {
		confidence := readNumber(v, prefix+"confidence")
		origin.Confidence = &confidence
	}
	return origin
}

func parseLink(value any, field string) model.Link {
	raw := readMap(value, field)
	link := model.Link{To: readString(raw["to"], field+".to"), Type: model.DefaultLinkType}
	optional(raw, "type", field+".", readString, &link.Type)
	link.Origin = parseOrigin(raw, field+".")
	link.Attachments = readAttachments(raw, field)
	optional(raw, "via", field+".", readString, &link.Via)
	link.Call = parseCall(raw, field+".")
	return link
}

var envReference = regexp.MustCompile(`^env:[A-Z0-9_]+$`)

// parseCall reads how to reach the other end of a link or connection.
func parseCall(raw map[string]any, prefix string) (call model.Call) {
	if v := raw["info"]; v != nil {
		if _, isText := v.(string); !isText {
			readMap(v, prefix+"info")
		}
		call.Info = v
	}
	if v := raw["auth"]; v != nil {
		auth, ok := v.(string)
		if !ok || !envReference.MatchString(auth) {
			fail(prefix+"auth", "must name an environment variable, as env:NAME")
		}
		call.Auth = auth
	}
	if read := readList(raw["read"], prefix+"read", readString); len(read) > 0 {
		call.Read = read
	}
	return call
}

func parseConnection(value any, field string) model.Connection {
	raw := readMap(value, field)
	prefix := field + "."
	connection := model.Connection{Role: readString(raw["role"], prefix+"role"), Use: readString(raw["use"], prefix+"use")}
	connection.Origin = parseOrigin(raw, prefix)
	connection.Attachments = readAttachments(raw, field)
	optional(raw, "kind", prefix, func(v any, f string) string { return readOneOf(v, f, model.ConnectionKinds) }, &connection.Kind)
	call := parseCall(raw, prefix)
	connection.Info, connection.Auth = call.Info, call.Auth
	// A connection always says what may be read, even when that is nothing.
	if connection.Read = call.Read; connection.Read == nil {
		connection.Read = []string{}
	}
	optional(raw, "on", prefix, readString, &connection.On)
	return connection
}

func parseFact(value any, field string) model.Fact {
	raw := readMap(value, field)
	return model.Fact{Fact: readString(raw["fact"], field+".fact"), Origin: parseOrigin(raw, field+".")}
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
		Name:        name,
		Aliases:     readList(raw["aliases"], "aliases", readString),
		Owners:      readList(raw["owners"], "owners", readString),
		Docs:        readList(raw["docs"], "docs", parseDoc),
		Deployments: readList(raw["deployments"], "deployments", parseDeployment),
		Links:       readList(raw["links"], "links", parseLink),
		Connections: readList(raw["connections"], "connections", parseConnection),
		Facts:       readList(raw["facts"], "facts", parseFact),
		Body:        body,
	}
	optional(raw, "repo", "", readString, &app.Repo)
	if v := raw["path"]; v != nil {
		p := readString(v, "path")
		app.Path = &p
	}
	optional(raw, "description", "", readString, &app.Description)
	return app, nil
}

var entryName = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]*$`)

// AssertEntryName checks a role or status name.
func AssertEntryName(name, field string) error {
	if !entryName.MatchString(name) {
		return fmt.Errorf("%s: must match %s", field, entryName)
	}
	return nil
}

// AssertStatusName is AssertEntryName that also refuses the reserved name.
func AssertStatusName(name, field string) error {
	if err := AssertEntryName(name, field); err != nil {
		return err
	}
	if name == model.AllStatuses {
		return fmt.Errorf("%s: must match the rule for names and not be %q", field, model.AllStatuses)
	}
	return nil
}

// parseEntries reads a list the user owns: each entry is a name, or a map with a name and more.
// Nil when the workspace does not define it.
func parseEntries[T any](value any, section string, entry func(raw map[string]any, name, field string) T) []T {
	if value == nil {
		return nil
	}
	seen := map[string]bool{}
	return readList(value, section, func(item any, field string) T {
		raw := map[string]any{"name": item}
		if _, isName := item.(string); !isName {
			raw = readMap(item, field)
		}
		name := readString(raw["name"], field+".name")
		if seen[name] {
			fail(section, "must not repeat a name")
		}
		seen[name] = true
		return entry(raw, name, field)
	})
}

func parseStatus(raw map[string]any, name, field string) model.BoardStatus {
	check(AssertStatusName(name, field+".name"))
	closed, isBool := raw["closed"].(bool)
	if raw["closed"] != nil && !isBool {
		fail(field+".closed", "must be true or false")
	}
	return model.BoardStatus{Name: name, Closed: closed}
}

func parseRole(raw map[string]any, name, field string) model.Role {
	check(AssertEntryName(name, field+".name"))
	r := model.Role{Name: name, Attachments: readAttachments(raw, field)}
	optional(raw, "description", field+".", readString, &r.Description)
	return r
}

func parseSection[T any](raw map[string]any, section string, entry func(map[string]any, string) T) map[string]T {
	out := map[string]T{}
	if raw[section] == nil {
		return out
	}
	for key, value := range readMap(raw[section], section) {
		field := section + "." + key
		m := map[string]any{}
		if value != nil {
			m = readMap(value, field)
		}
		out[key] = entry(m, field)
	}
	return out
}

func parseRepo(raw map[string]any, field string) (r model.RepoRef) {
	optional(raw, "path", field+".", readString, &r.Path)
	optional(raw, "url", field+".", readString, &r.URL)
	return r
}

func parseConnector(raw map[string]any, field string) model.Connector {
	details := map[string]any{}
	for k, v := range raw {
		if k != "skills" && k != "agents" && k != "plugins" {
			details[k] = v
		}
	}
	return model.Connector{Details: details, Attachments: readAttachments(raw, field)}
}

// ParseWorkspace reads workspace.yml.
func ParseWorkspace(text string) (ws model.Workspace, err error) {
	defer catch(&err)
	node, err := parseNode(text, "workspace")
	check(err)
	data, err := (&converter{}).value(node)
	if err != nil {
		return ws, fmt.Errorf("workspace: %w", err)
	}
	raw := map[string]any{}
	if data != nil {
		raw = readMap(data, "workspace")
	}
	ws = model.Workspace{
		Repos:      parseSection(raw, "repos", parseRepo),
		Connectors: parseSection(raw, "connectors", parseConnector),
		Parties:    parseSection(raw, "parties", func(m map[string]any, _ string) map[string]any { return m }),
	}
	ws.RepoKeys = repoKeyOrder(node, ws.Repos)
	optional(raw, "team", "", readString, &ws.Team)
	ws.Statuses = parseEntries(raw["statuses"], "statuses", parseStatus)
	if ws.Statuses != nil && len(ws.Statuses) == 0 {
		fail("statuses", "needs at least one status")
	}
	ws.Roles = parseEntries(raw["roles"], "roles", parseRole)
	return ws, nil
}

// repoKeyOrder is the repo keys in the order the file lists them.
func repoKeyOrder(root *yaml.Node, repos map[string]model.RepoRef) []string {
	keys := make([]string, 0, len(repos))
	if root != nil && root.Kind == yaml.MappingNode {
		for i := 0; i+1 < len(root.Content); i += 2 {
			value := root.Content[i+1]
			if value.Kind == yaml.AliasNode {
				value = value.Alias
			}
			if root.Content[i].Value != "repos" || value.Kind != yaml.MappingNode {
				continue
			}
			for j := 0; j+1 < len(value.Content); j += 2 {
				keys = append(keys, value.Content[j].Value)
			}
		}
	}
	return keys
}
