package legacy

// Everything that gets written is redacted first. Ids stay raw, so records still find each other.

import (
	"cmp"
	"maps"
	"slices"
	"strings"

	"constellation/internal/shared"
)

// record is a node or an edge, redacted.
type record map[string]any

// str is the field as text, "" when it is absent or something else.
func (r record) str(key string) string {
	s, _ := r[key].(string)
	return s
}

func (r record) props() map[string]any {
	m, _ := r["props"].(map[string]any)
	return m
}

type cleaner struct{ redacted int }

func (c *cleaner) secret() string {
	c.redacted++
	return shared.Redacted
}

// text redacts a string: all of a secret one, unless it only names it, else what looks like a secret in it.
func (c *cleaner) text(value string, isSecret bool) string {
	if !isSecret {
		out, found := shared.RedactCounting(value)
		c.redacted += found
		return out
	}
	if value == "" || strings.HasPrefix(value, "env:") {
		return value
	}
	return c.secret()
}

func (c *cleaner) mapping(value map[string]any, isSecret bool) map[string]any {
	// `{ name: "DB_PASSWORD", value: … }` names its secret in a sibling.
	namedBySibling := false
	for _, key := range []string{"name", "key"} {
		if n, ok := value[key].(string); ok && shared.SecretKey.MatchString(n) {
			namedBySibling = true
		}
	}
	out := make(map[string]any, len(value))
	for k, item := range value {
		out[k] = c.clean(item, isSecret || shared.SecretKey.MatchString(k) || namedBySibling && k == "value")
	}
	return out
}

// clean copies the value without its secrets. `isSecret` is inherited from the key the value sits under.
func (c *cleaner) clean(value any, isSecret bool) any {
	switch v := value.(type) {
	case string:
		return c.text(v, isSecret)
	case float64:
		if isSecret {
			return c.secret()
		}
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			out[i] = c.clean(item, isSecret)
		}
		return out
	case map[string]any:
		return c.mapping(v, isSecret)
	}
	return value
}

// live is the records that were not deleted, sorted by id and with their secrets removed.
// The fields named in `keep` are left as they were.
func (c *cleaner) live(all []map[string]any, keep ...string) []record {
	var records []record
	for _, raw := range all {
		if raw["tombstoned"] != true {
			records = append(records, raw)
		}
	}
	slices.SortStableFunc(records, func(a, b record) int { return cmp.Compare(a.str("id"), b.str("id")) })
	for i, raw := range records {
		rest := maps.Clone(raw)
		for _, key := range keep {
			delete(rest, key)
		}
		out := c.mapping(rest, false)
		for _, key := range keep {
			if v, ok := raw[key]; ok {
				out[key] = v
			}
		}
		records[i] = out
	}
	return records
}
