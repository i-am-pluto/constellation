package repo

import (
	"fmt"
	"regexp"

	"constellation/internal/model"
	"go.yaml.in/yaml/v3"
)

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

// readFlag is a true or false that is false when left out.
func readFlag(raw map[string]any, key, field string) bool {
	flag, isBool := raw[key].(bool)
	if raw[key] != nil && !isBool {
		fail(field+"."+key, "must be true or false")
	}
	return flag
}

func parseStatus(raw map[string]any, name, field string) model.BoardStatus {
	check(AssertStatusName(name, field+".name"))
	return model.BoardStatus{Name: name, Closed: readFlag(raw, "closed", field)}
}

func parseRole(raw map[string]any, name, field string) model.Role {
	check(AssertEntryName(name, field+".name"))
	r := model.Role{Name: name, Expected: readFlag(raw, "expected", field), Attachments: readAttachments(raw, field)}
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
