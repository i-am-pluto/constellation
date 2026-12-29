package legacy

// Small transformations of the previous graph's free-form values, and the names it used.

import (
	"maps"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

const (
	nodeApplication = "application"
	nodeRepository  = "repository"
	nodeDeployment  = "deployment"
	nodeInterface   = "interface"
	nodeConnector   = "connector"
	nodeParty       = "party"
	nodeTask        = "task"
	nodeDocument    = "document"

	edgeContains     = "contains"
	edgeDeployedAs   = "deployed_as"
	edgeSendsTo      = "sends_to"
	edgeReceivesFrom = "receives_from"
	edgeDependsOn    = "depends_on"
	edgeCalledBy     = "called_by"
	edgeOwnedBy      = "owned_by"
	edgeDocumentedIn = "documented_in"
)

// The prefix of an edge's `source`, as who claimed it.
var authorBySource = map[string]string{"user": "person", "scanner": "scanner", "model": "agent"}

// The old board's columns on the new one. Anything else is left to default.
var taskStatusByLegacy = map[string]string{
	"todo": "todo", "approved": "todo", "in_progress": "in_progress", "mr_raised": "review", "testing": "review",
	"merged": "done", "uat": "done", "prod": "done", "rejected": "rejected",
}

// object is a mapping that keeps the order its keys were set in.
type object []repo.Field

// set replaces the value of a key where it is, or appends it.
func (o *object) set(key string, value any) {
	for i := range *o {
		if (*o)[i].Key == key {
			(*o)[i].Value = value
			return
		}
	}
	*o = append(*o, repo.Field{Key: key, Value: value})
}

// setText sets a key only when there is text for it.
func (o *object) setText(key, value string) {
	if value != "" {
		o.set(key, value)
	}
}

// copyFrom sets a key only when the source has it, whatever its value.
func (o *object) copyFrom(source map[string]any, key string) {
	if v, ok := source[key]; ok {
		o.set(key, v)
	}
}

// spread sets every key of the map but the skipped ones, sorted.
func (o *object) spread(m map[string]any, skip ...string) {
	for _, key := range slices.Sorted(maps.Keys(m)) {
		if !slices.Contains(skip, key) {
			o.set(key, m[key])
		}
	}
}

func without(m map[string]any, keys ...string) map[string]any {
	out := maps.Clone(m)
	for _, key := range keys {
		delete(out, key)
	}
	return out
}

func text(value any) string {
	s, _ := value.(string)
	return s
}

func redactID(r record) string { return shared.Redact(r.str("id")) }

// legacyDetails adds the edge details that the record it becomes has no field for.
func (o *object) legacyDetails(info string, props map[string]any) {
	o.setText("legacy_info", info)
	if len(props) > 0 {
		o.set("legacy_props", props)
	}
}

// preserveReservedKeys keeps what the record's own `name` and `legacy` fields would overwrite.
func preserveReservedKeys(props map[string]any, name string) object {
	var out object
	out.spread(props, "name", "legacy")
	if v, ok := props["name"]; ok && v != name {
		out.set("legacy_name", v)
	}
	if v, ok := props["legacy"]; ok {
		out.set("legacy_legacy", v)
	}
	return out
}

// Strictly `path:line`: a URL or `path:line:column` must not turn into a citation.
var pathAndLine = regexp.MustCompile(`^([^:\s\v\p{Z}\x{feff}]+):([1-9]\d*)$`)

// splitEvidence turns the `evidence` of an edge, as recorded `path:line` strings, into evidence in `repository`;
// anything else is carried over as it was.
func splitEvidence(props map[string]any, repository string) (evidence []any, rest []any) {
	value, present := props["evidence"]
	items, isList := value.([]any)
	if !isList && present {
		items = []any{value}
	}
	for _, item := range items {
		match := pathAndLine.FindStringSubmatch(text(item))
		if match == nil || repository == "" {
			rest = append(rest, item)
			continue
		}
		var line any
		if n, err := strconv.Atoi(match[2]); err == nil {
			line = n
		} else {
			line, _ = strconv.ParseFloat(match[2], 64)
		}
		evidence = append(evidence, object{{Key: "repo", Value: repository}, {Key: "path", Value: match[1]}, {Key: "line", Value: line}})
	}
	return evidence, rest
}

const (
	maxSlugLength = 100
	fallbackSlug  = "item"
)

var notInSlug = regexp.MustCompile(`[^a-z0-9._-]+`)

// slugger gives file-safe names, unique within their group.
type slugger map[[2]string]bool

func (taken slugger) slug(group, name string) string {
	base := strings.TrimLeft(notInSlug.ReplaceAllString(strings.ToLower(name), "-"), "._-")
	base = base[:min(len(base), maxSlugLength)]
	if base == "" {
		base = fallbackSlug
	}
	slug := base
	for i := 2; taken[[2]string{group, slug}]; i++ {
		slug = base + "-" + strconv.Itoa(i)
	}
	taken[[2]string{group, slug}] = true
	return slug
}
