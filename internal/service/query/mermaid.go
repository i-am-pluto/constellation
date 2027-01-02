package query

import (
	"cmp"
	"fmt"
	"maps"
	"slices"
	"strings"
	"unicode"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// labelPunctuation is what a quoted label holds as written. Anything else could end the label, start a
// directive or be read as markup, and is written as its character code.
const labelPunctuation = " ._-/,:()[]?+=*'!"

// label is the text as it may be shown inside a quoted label. It redacts, as the diagram is not
// printed the way other answers are.
func label(text string) string {
	var out strings.Builder
	for _, r := range shared.Redact(text) {
		switch {
		case unicode.IsLetter(r) || unicode.IsDigit(r) || strings.ContainsRune(labelPunctuation, r):
			out.WriteRune(r)
		case unicode.IsSpace(r) || !unicode.IsPrint(r):
			out.WriteByte(' ')
		default:
			fmt.Fprintf(&out, "#%d;", r)
		}
	}
	return out.String()
}

func labels(texts []string) string {
	out := make([]string, len(texts))
	for i, text := range texts {
		out[i] = label(text)
	}
	return strings.Join(out, ", ")
}

// few shows some of the values: a node with thirty clusters on it would not be read.
func few(texts []string) string {
	const shown = 3
	if more := len(texts) - shown; more > 0 {
		return labels(texts[:shown]) + fmt.Sprintf(", +%d more", more)
	}
	return labels(texts)
}

// runsOn is where a node says it runs, empty when that is not recorded or nowhere.
func runsOn(p *model.Placement) string {
	switch {
	case p == nil || p.None != "":
		return ""
	case p.Lookup != nil:
		return "<br/>runs on: looked up"
	}
	entries := make([]string, len(p.Targets))
	for i, t := range p.Targets {
		var levels []string
		for _, part := range []struct {
			not    string
			values map[string][]string
		}{{"", t.Where}, {"not ", t.Except}} {
			for _, level := range slices.Sorted(maps.Keys(part.values)) {
				values := few(part.values[level])
				if shared.SecretUnder(false, level) {
					values = label(shared.Redacted)
				}
				levels = append(levels, label(level)+": "+part.not+values)
			}
		}
		entries[i] = cmp.Or(strings.Join(levels, ", "), "every target")
	}
	return "<br/>runs on: " + strings.Join(entries, "<br/>and: ")
}

// arrow is dashed for a guessed edge, and says when it may be stale.
func arrow(e model.GraphEdge) string {
	switch {
	case e.Guessed && e.Stale:
		return `-. "stale?" .->`
	case e.Guessed:
		return "-.->"
	case e.Stale:
		return `-- "stale?" -->`
	}
	return "-->"
}

// hidden is the nodes that only a hub names.
func hidden(v *model.GraphView) map[string]bool {
	out := map[string]bool{}
	for _, h := range v.Hubs {
		for _, name := range h.Apps {
			out[name] = true
		}
	}
	for _, h := range v.Hubs {
		delete(out, h.App)
	}
	for _, e := range v.Edges {
		delete(out, e.From)
		delete(out, e.To)
	}
	return out
}

// Mermaid draws the graph as a flowchart, so that a person can review it. Nodes have generated ids, so
// that no name is ever read as part of the diagram.
func Mermaid(v *model.GraphView) string {
	var out strings.Builder
	out.WriteString("flowchart LR\n")
	ids, skip := make(map[string]int, len(v.Nodes)), hidden(v)
	for i, n := range v.Nodes {
		if skip[n.Name] {
			continue
		}
		ids[n.Name] = i
		gaps := ""
		if len(n.NotRecorded) > 0 {
			gaps = "<br/>not recorded: " + labels(n.NotRecorded)
		}
		fmt.Fprintf(&out, "  n%d[\"%s%s\"]\n", i, label(n.Name), runsOn(n.Placement)+gaps)
	}
	for _, e := range v.Edges {
		fmt.Fprintf(&out, "  n%d %s n%d\n", ids[e.From], arrow(e), ids[e.To])
	}
	for i, h := range v.Hubs {
		fmt.Fprintf(&out, "  h%d([\"%d apps: %s\"])\n", i, len(h.Apps), labels(h.Apps))
		if h.Direction == hubOut {
			fmt.Fprintf(&out, "  n%d --> h%d\n", ids[h.App], i)
		} else {
			fmt.Fprintf(&out, "  h%d --> n%d\n", i, ids[h.App])
		}
	}
	return out.String()
}
