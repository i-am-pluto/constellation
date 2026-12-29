package legacy

import (
	"maps"
	"math"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"

	"go.yaml.in/yaml/v3"
)

const unmappedFile = "unmapped.yml"

// maxExactInteger is the largest integer a JSON number holds exactly.
const maxExactInteger = 1<<53 - 1

func scalar(tag, value string) *yaml.Node {
	return &yaml.Node{Kind: yaml.ScalarNode, Tag: tag, Value: value}
}

func stringNode(value string) *yaml.Node {
	node := scalar("!!str", value)
	// A block scalar would lose carriage returns, and can misread leading blanks and tabs.
	if strings.Contains(value, "\n") &&
		(strings.ContainsAny(value, "\r\t\u0085\u2028\u2029") || strings.HasPrefix(value, " ") || strings.HasPrefix(value, "\n")) {
		node.Style = yaml.DoubleQuotedStyle
	}
	return node
}

// toNode builds the YAML tree here, so that objects keep their order and every string reads back as written.
func toNode(value any) (*yaml.Node, error) {
	switch v := value.(type) {
	case object:
		return mappingNode(v)
	case map[string]any:
		var sorted object
		sorted.spread(v)
		return mappingNode(sorted)
	case []any:
		return sequence(v)
	case []string:
		return sequence(v)
	case string:
		return stringNode(v), nil
	case float64:
		if v == math.Trunc(v) && math.Abs(v) <= maxExactInteger {
			value = int64(v)
		}
	}
	node := &yaml.Node{}
	return node, node.Encode(value)
}

func mappingNode(fields object) (*yaml.Node, error) {
	node := &yaml.Node{Kind: yaml.MappingNode}
	for _, field := range fields {
		child, err := toNode(field.Value)
		if err != nil {
			return nil, err
		}
		node.Content = append(node.Content, stringNode(field.Key), child)
	}
	return node, nil
}

func sequence[T any](items []T) (*yaml.Node, error) {
	node := &yaml.Node{Kind: yaml.SequenceNode}
	for _, item := range items {
		child, err := toNode(item)
		if err != nil {
			return nil, err
		}
		node.Content = append(node.Content, child)
	}
	return node, nil
}

func toYAML(value any) (string, error) {
	node, err := toNode(value)
	if err != nil {
		return "", err
	}
	return repo.ToYAML(node)
}

func bySlug(sections ordered[section]) object {
	out := object{}
	for _, s := range sections.values() {
		out.set(s.slug, s.entry)
	}
	return out
}

// exportedRoles is the defaults plus the roles only the old graph had, or nil when the defaults cover it.
func (s *exportState) exportedRoles() []string {
	roles := make([]string, len(model.DefaultRoles))
	for i, r := range model.DefaultRoles {
		roles[i] = r.Name
	}
	defaults := len(roles)
	for _, app := range s.apps.values() {
		for _, c := range app.connections {
			for _, field := range c.(object) {
				if field.Key == "role" && !slices.Contains(roles, field.Value.(string)) {
					roles = append(roles, field.Value.(string))
				}
			}
		}
	}
	if len(roles) == defaults {
		return nil
	}
	return roles
}

func (s *exportState) renderWorkspace() (string, error) {
	var out object
	if roles := s.exportedRoles(); roles != nil {
		out.set("roles", roles)
	}
	out.set("repos", bySlug(s.repos))
	out.set("connectors", bySlug(s.connectors))
	out.set("parties", bySlug(s.parties))
	return toYAML(out)
}

// appFrontmatter is the app as `repo.ParseApp` reads it, with empty lists left out.
func appFrontmatter(app *appEntry) object {
	front := object{{Key: "name", Value: app.name}}
	addList(&front, "aliases", app.aliases)
	addList(&front, "owners", app.owners)
	addList(&front, "docs", app.docs)
	addList(&front, "deployments", app.deployments)
	addList(&front, "legacy", app.legacy)
	front.setText("repo", app.repo)
	addList(&front, "links", app.links)
	addList(&front, "connections", app.connections)
	return front
}

// appLeftovers is what of the app has no field of its own.
func appLeftovers(app *appEntry) object {
	var leftovers object
	if len(app.props) > 0 {
		leftovers.set("props", app.props)
	}
	for _, group := range app.leftovers.keys {
		var entries object
		details := app.leftovers.byID[group]
		for _, key := range details.keys {
			entries.set(key, details.byID[key])
		}
		leftovers.set(group, entries)
	}
	return leftovers
}

// appBody shows the leftovers, and is empty when there are none.
func appBody(app *appEntry) (string, error) {
	leftovers := appLeftovers(app)
	if len(leftovers) == 0 {
		return "", nil
	}
	yml, err := toYAML(leftovers)
	return "# " + app.name + "\n\nFrom the previous graph:\n\n```yaml\n" + yml + "```\n", err
}

func renderApp(app *appEntry) (string, error) {
	front, err := toYAML(appFrontmatter(app))
	if err != nil {
		return "", err
	}
	body, err := appBody(app)
	return "---\n" + front + "---\n" + body, err
}

func renderTask(task *taskEntry) (string, error) {
	front := object{{Key: "id", Value: redactID(task.node)}}
	if v, ok := task.node["name"]; ok {
		front.set("title", v)
	}
	front.setText("status", taskStatusByLegacy[text(task.node.props()["status"])])
	front.set("apps", task.apps)
	front.copyFrom(task.node, "props")
	if len(task.legacy) > 0 {
		front.set("legacy", task.legacy)
	}
	yml, err := toYAML(front)
	return "---\n" + yml + "---\n", err
}

func (s *exportState) unmapped(records []record) []any {
	out := []any{}
	for _, r := range records {
		if s.isWritten(r) {
			continue
		}
		copied := maps.Clone(r)
		copied["id"] = redactID(r)
		if _, isEdge := r["src"]; isEdge {
			for _, key := range []string{"src", "dst"} {
				copied[key] = shared.Redact(r.str(key))
			}
		}
		out = append(out, map[string]any(copied))
	}
	return out
}

func (s *exportState) render(nodes, edges []record) (fileSet, error) {
	files := fileSet{content: map[string]string{}}
	var err error
	add := func(name, content string, failed error) {
		if err == nil {
			err = failed
		}
		files.add(name, content)
	}
	workspace, failed := s.renderWorkspace()
	add(model.WorkspaceFile, workspace, failed)
	for _, app := range s.apps.values() {
		content, failed := renderApp(app)
		add(model.AppsDir+"/"+app.name+model.MarkdownExt, content, failed)
	}
	for _, task := range s.tasks.values() {
		content, failed := renderTask(task)
		add(model.TasksDir+"/"+task.slug+model.MarkdownExt, content, failed)
	}
	unmapped, failed := toYAML(object{{Key: "nodes", Value: s.unmapped(nodes)}, {Key: "edges", Value: s.unmapped(edges)}})
	add(unmappedFile, unmapped, failed)
	return files, err
}
