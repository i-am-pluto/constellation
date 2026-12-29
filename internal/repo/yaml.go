package repo

import (
	"bytes"
	"errors"
	"fmt"
	"math"
	"regexp"
	"strings"
	"unicode/utf8"

	"go.yaml.in/yaml/v3"
)

var (
	frontmatterPattern = regexp.MustCompile(`(?s)^---[ \t]*\r?\n(.*?\r?\n)??---[ \t]*(?:\r?\n|\z)`)
	yamlErrorLine      = regexp.MustCompile(`line (\d+)`)
)

const byteOrderMark = "\ufeff"

// Aliases are expanded at most this often, so a small file cannot become a huge value.
const maxAliases = 100

// Field is one key of a YAML mapping, in the order it was written.
type Field struct {
	Key   string
	Value any
}

// parseNode is the document's root node, nil for an empty document.
// The library's messages can quote the file, so only the line is passed on.
func parseNode(text, field string) (*yaml.Node, error) {
	var document yaml.Node
	if err := yaml.Unmarshal([]byte(text), &document); err != nil {
		if at := yamlErrorLine.FindStringSubmatch(err.Error()); at != nil {
			return nil, fmt.Errorf("%s: invalid YAML: syntax error at line %s", field, at[1])
		}
		return nil, fmt.Errorf("%s: invalid YAML: unresolved or excessive alias", field)
	}
	if len(document.Content) == 0 {
		return nil, nil
	}
	return document.Content[0], nil
}

type converter struct{ aliases int }

var errYAML = errors.New("invalid YAML")

// value reads a node the way YAML 1.2 does: a date stays the text that was written.
func (c *converter) value(node *yaml.Node) (any, error) {
	if node == nil {
		return nil, nil
	}
	switch node.Kind {
	case yaml.AliasNode:
		if c.aliases++; c.aliases > maxAliases {
			return nil, fmt.Errorf("%w: unresolved or excessive alias", errYAML)
		}
		return c.value(node.Alias)
	case yaml.SequenceNode:
		return c.list(node)
	case yaml.MappingNode:
		return c.mapping(node)
	}
	return scalar(node), nil
}

func (c *converter) list(node *yaml.Node) ([]any, error) {
	list := make([]any, len(node.Content))
	for i, item := range node.Content {
		var err error
		if list[i], err = c.value(item); err != nil {
			return nil, err
		}
	}
	return list, nil
}

func (c *converter) mapping(node *yaml.Node) (map[string]any, error) {
	m := make(map[string]any, len(node.Content)/2)
	for i := 0; i+1 < len(node.Content); i += 2 {
		key, err := c.value(node.Content[i])
		if err != nil {
			return nil, err
		}
		name := ""
		if key != nil {
			name = fmt.Sprint(key)
		}
		if _, repeated := m[name]; repeated {
			return nil, fmt.Errorf("%w: DUPLICATE_KEY at line %d", errYAML, node.Content[i].Line)
		}
		if m[name], err = c.value(node.Content[i+1]); err != nil {
			return nil, err
		}
	}
	return m, nil
}

// scalar keeps anything that is not null, a boolean or a number as the written text.
func scalar(node *yaml.Node) any {
	switch node.ShortTag() {
	case "!!null":
		return nil
	case "!!bool", "!!int", "!!float":
		var v any
		if err := node.Decode(&v); err != nil {
			return node.Value
		}
		// JSON cannot hold these.
		if f, ok := v.(float64); ok && (math.IsNaN(f) || math.IsInf(f, 0)) {
			return nil
		}
		return v
	}
	return node.Value
}

// ParseYAML reads untrusted YAML. Errors name `field` and never quote the text.
func ParseYAML(text, field string) (any, error) {
	node, err := parseNode(text, field)
	if err != nil {
		return nil, err
	}
	value, err := (&converter{}).value(node)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", field, err)
	}
	return value, nil
}

// orderedFields is the top mapping of `node` with its keys in the written order.
func orderedFields(node *yaml.Node) ([]Field, error) {
	for node != nil && node.Kind == yaml.AliasNode {
		node = node.Alias
	}
	if node == nil || node.Kind != yaml.MappingNode {
		return nil, nil
	}
	c := &converter{}
	fields := make([]Field, 0, len(node.Content)/2)
	for i := 0; i+1 < len(node.Content); i += 2 {
		value, err := c.value(node.Content[i+1])
		if err != nil {
			return nil, err
		}
		fields = append(fields, Field{node.Content[i].Value, value})
	}
	return fields, nil
}

// ToYAML renders with two spaces of indent. A []Field is a mapping in that order.
func ToYAML(value any) (string, error) {
	if fields, ok := value.([]Field); ok {
		node := &yaml.Node{Kind: yaml.MappingNode}
		for _, field := range fields {
			var key, val yaml.Node
			if err := key.Encode(field.Key); err != nil {
				return "", err
			}
			if err := val.Encode(field.Value); err != nil {
				return "", err
			}
			node.Content = append(node.Content, &key, &val)
		}
		value = node
	}
	var out bytes.Buffer
	encoder := yaml.NewEncoder(&out)
	encoder.SetIndent(2)
	if err := encoder.Encode(value); err != nil {
		return "", err
	}
	if err := encoder.Close(); err != nil {
		return "", err
	}
	return out.String(), nil
}

// frontmatterSpan locates the YAML between the two `---` lines of `clean`.
func frontmatterSpan(clean string) (start, end, bodyAt int, ok bool) {
	at := frontmatterPattern.FindStringSubmatchIndex(clean)
	if at == nil {
		return 0, 0, 0, false
	}
	if at[2] < 0 {
		return 0, 0, at[1], true
	}
	return at[2], at[3], at[1], true
}

// splitFrontmatter gives the frontmatter's node (present is false when there is none) and the body.
func splitFrontmatter(text string) (node *yaml.Node, present bool, body string, err error) {
	clean := strings.TrimPrefix(text, byteOrderMark)
	start, end, bodyAt, ok := frontmatterSpan(clean)
	if !ok {
		return nil, false, clean, nil
	}
	node, err = parseNode(clean[start:end], "frontmatter")
	return node, true, clean[bodyAt:], err
}

// frontmatter is splitFrontmatter with the YAML read into a value.
func frontmatter(text string) (data any, present bool, body string, err error) {
	node, present, body, err := splitFrontmatter(text)
	if err != nil || !present {
		return nil, present, body, err
	}
	data, err = (&converter{}).value(node)
	if err != nil {
		err = fmt.Errorf("frontmatter: %w", err)
	}
	return data, present, body, err
}

// lineStart is the offset of the 1-based line.
func lineStart(text string, line int) int {
	at := 0
	for ; line > 1; line-- {
		next := strings.IndexByte(text[at:], '\n')
		if next < 0 {
			return len(text)
		}
		at += next + 1
	}
	return at
}

// ReplaceConnectionRole changes `role: from` to `to` in an app file, leaving every other byte as it was.
func ReplaceConnectionRole(text, from, to string) string {
	clean := strings.TrimPrefix(text, byteOrderMark)
	start, end, _, ok := frontmatterSpan(clean)
	if !ok {
		return text
	}
	source := clean[start:end]
	root, err := parseNode(source, "frontmatter")
	if err != nil {
		return text
	}
	positions := roleOffsets(source, root, from)
	// Last first, so earlier offsets stay right.
	for i := len(positions) - 1; i >= 0; i-- {
		source = source[:positions[i]] + to + source[positions[i]+len(from):]
	}
	prefix := text[:len(text)-len(clean)]
	return prefix + clean[:start] + source + clean[end:]
}

// mappingValue is the value of `key` in a mapping node, nil when there is none.
func mappingValue(node *yaml.Node, key string) *yaml.Node {
	if node == nil || node.Kind != yaml.MappingNode {
		return nil
	}
	for i := 0; i+1 < len(node.Content); i += 2 {
		if node.Content[i].Value == key {
			return node.Content[i+1]
		}
	}
	return nil
}

// roleOffsets is where `source` names the role in a connection.
func roleOffsets(source string, root *yaml.Node, role string) []int {
	connections := mappingValue(root, "connections")
	if connections == nil || connections.Kind != yaml.SequenceNode {
		return nil
	}
	var offsets []int
	for _, connection := range connections.Content {
		value := mappingValue(connection, "role")
		if value == nil || value.Kind != yaml.ScalarNode || value.Value != role {
			continue
		}
		at := nodeOffset(source, value)
		line, _, _ := strings.Cut(source[at:], "\n")
		// The value may be quoted or tagged, so it is searched for from where the node starts.
		if found := strings.Index(line, role); found >= 0 {
			offsets = append(offsets, at+found)
		}
	}
	return offsets
}

// nodeOffset is the byte offset of a node; columns count characters.
func nodeOffset(source string, node *yaml.Node) int {
	at := lineStart(source, node.Line)
	for range node.Column - 1 {
		_, size := utf8.DecodeRuneInString(source[at:])
		at += size
	}
	return at
}

// ReplaceSection sets the top-level key `section` of a YAML file, keeping the rest of it and its comments.
func ReplaceSection(text, section string, items any) (string, error) {
	root, err := parseNode(text, "workspace")
	if err != nil {
		return "", err
	}
	if root != nil && root.Kind != yaml.MappingNode {
		return "", errors.New("workspace: must be a map")
	}
	// A `{ ... }` file has no lines to cut out, so it is written again as a whole.
	if root != nil && root.Style&yaml.FlowStyle != 0 {
		return setInNode(root, section, items)
	}
	rendered, err := ToYAML(map[string]any{section: items})
	if err != nil {
		return "", err
	}
	start, end, found := sectionSpan(text, root, section)
	if !found {
		if text != "" && !strings.HasSuffix(text, "\n") {
			text += "\n"
		}
		return text + rendered, nil
	}
	return text[:start] + rendered + text[end:], nil
}

func setInNode(root *yaml.Node, section string, items any) (string, error) {
	var value yaml.Node
	if err := value.Encode(items); err != nil {
		return "", err
	}
	if old := mappingValue(root, section); old != nil {
		*old = value
	} else {
		root.Content = append(root.Content, &yaml.Node{Kind: yaml.ScalarNode, Value: section}, &value)
	}
	root.Style = 0
	return ToYAML(root)
}

// sectionSpan is the bytes of the top-level key `section` and its value.
func sectionSpan(text string, root *yaml.Node, section string) (start, end int, found bool) {
	for i := 0; root != nil && i+1 < len(root.Content); i += 2 {
		if root.Content[i].Value != section {
			continue
		}
		start, end = lineStart(text, root.Content[i].Line), len(text)
		if i+2 < len(root.Content) {
			end = lineStart(text, root.Content[i+2].Line)
		}
		return start, beforeComments(text, start, end), true
	}
	return 0, 0, false
}

// beforeComments moves end back over blank lines and unindented comments: they belong to what follows.
func beforeComments(text string, start, end int) int {
	for end > start {
		previous := strings.LastIndexByte(text[:end-1], '\n') + 1
		line := strings.TrimRight(text[previous:end], "\r\n")
		if previous <= start || !(strings.TrimSpace(line) == "" || strings.HasPrefix(line, "#")) {
			break
		}
		end = previous
	}
	return end
}
