package repo

import (
	"slices"
	"strings"

	"go.yaml.in/yaml/v3"
)

const notApplicableKey = "not_applicable"

// ReplaceRole moves what an app file says about the role `from` to `to`: its connections and its
// `not_applicable` key, leaving every other byte as it was. A key is dropped instead, and that section
// written again: `from`'s when `to` is "" or already has a reason of its own, and both when the app ends
// up with a connection for `to`. It fails when the file could not be read after that.
func ReplaceRole(text, from, to string) (string, error) {
	clean := strings.TrimPrefix(text, byteOrderMark)
	start, end, _, ok := frontmatterSpan(clean)
	if !ok {
		return text, nil
	}
	source := clean[start:end]
	root, err := parseNode(source, "frontmatter")
	if err != nil {
		return "", err
	}
	excused := mappingValue(root, notApplicableKey)
	var dropped []string
	switch {
	case to != "" && (connects(root, from) || connects(root, to)):
		dropped = []string{from, to}
	case to == "" || mappingValue(excused, to) != nil:
		dropped = []string{from}
	}
	dropped = slices.DeleteFunc(dropped, func(role string) bool { return mappingValue(excused, role) == nil })
	if len(dropped) > 0 {
		for _, role := range dropped {
			dropKey(excused, role)
		}
		if source, err = ReplaceSection(source, notApplicableKey, excused); err != nil {
			return "", err
		}
		// An alias of a dropped anchor leaves nothing to read.
		if root, err = parseNode(source, "frontmatter"); err != nil {
			return "", err
		}
	}
	positions := roleOffsets(source, root, from)
	// Last first, so earlier offsets stay right.
	for i := len(positions) - 1; i >= 0; i-- {
		source = source[:positions[i]] + to + source[positions[i]+len(from):]
	}
	prefix := text[:len(text)-len(clean)]
	return prefix + clean[:start] + source + clean[end:], nil
}

func dropKey(mapping *yaml.Node, key string) {
	for i := 0; i+1 < len(mapping.Content); i += 2 {
		if mapping.Content[i].Value == key {
			mapping.Content = slices.Delete(mapping.Content, i, i+2)
			return
		}
	}
}

// connects says whether a connection of the app is for the role.
func connects(root *yaml.Node, role string) bool {
	connections := mappingValue(root, "connections")
	return connections != nil && slices.ContainsFunc(connections.Content, func(connection *yaml.Node) bool {
		named := mappingValue(connection, "role")
		return named != nil && named.Value == role
	})
}

// roleNodes is the scalars that name the role: in a connection, or as a `not_applicable` key.
func roleNodes(root *yaml.Node, role string) []*yaml.Node {
	var named []*yaml.Node
	add := func(node *yaml.Node) {
		if node != nil && node.Kind == yaml.ScalarNode && node.Value == role {
			named = append(named, node)
		}
	}
	if connections := mappingValue(root, "connections"); connections != nil && connections.Kind == yaml.SequenceNode {
		for _, connection := range connections.Content {
			add(mappingValue(connection, "role"))
		}
	}
	if excused := mappingValue(root, notApplicableKey); excused != nil && excused.Kind == yaml.MappingNode {
		for i := 0; i < len(excused.Content); i += 2 {
			add(excused.Content[i])
		}
	}
	return named
}

// roleOffsets is where `source` names the role, in the order written.
func roleOffsets(source string, root *yaml.Node, role string) []int {
	var offsets []int
	for _, node := range roleNodes(root, role) {
		at := nodeOffset(source, node)
		line, _, _ := strings.Cut(source[at:], "\n")
		// The value may be quoted or tagged, so it is searched for from where the node starts.
		if found := strings.Index(line, role); found >= 0 {
			offsets = append(offsets, at+found)
		}
	}
	slices.Sort(offsets)
	return offsets
}

// parseNotApplicable reads why roles do not apply to an app, keyed by role.
func parseNotApplicable(value any, field string) map[string]string {
	if value == nil {
		return nil
	}
	reasons := map[string]string{}
	for role, reason := range readMap(value, field) {
		reasons[role] = readString(reason, field+"."+role)
	}
	return reasons
}
