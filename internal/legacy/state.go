package legacy

// What the export has built so far, and the operations every step shares.

import (
	"reflect"
	"strings"
)

// ordered is a map that is read back in the order its keys were first set.
type ordered[T any] struct {
	keys []string
	byID map[string]T
}

func (o *ordered[T]) set(key string, value T) {
	if o.byID == nil {
		o.byID = map[string]T{}
	}
	if _, ok := o.byID[key]; !ok {
		o.keys = append(o.keys, key)
	}
	o.byID[key] = value
}

func (o *ordered[T]) values() []T {
	out := make([]T, len(o.keys))
	for i, key := range o.keys {
		out[i] = o.byID[key]
	}
	return out
}

type appEntry struct {
	name, repo                            string
	aliases, owners                       []string
	docs, deployments, links, connections []any
	legacy                                []string
	// props is what the app node had besides its aliases.
	props map[string]any
	// leftovers is the details with no field of their own, by group; they end up in the app file's body.
	leftovers ordered[*ordered[object]]
}

// section is one entry of a workspace.yml map.
type section struct {
	slug  string
	entry object
}

type taskEntry struct {
	slug         string
	node         record
	apps, legacy []string
}

type deploymentOf struct {
	app  *appEntry
	name string
}

// subject is an app an edge is about, and what the fact hangs on when that is not the app itself.
type subject struct {
	app *appEntry
	on  string
}

type exportState struct {
	nodesByID map[string]record
	// written is the records that made it into a file; the rest are listed in `unmapped.yml`.
	written                    map[uintptr]bool
	apps                       ordered[*appEntry]
	repos, connectors, parties ordered[section]
	tasks                      ordered[*taskEntry]
	appsOfRepo                 map[string][]*appEntry
	appsOfDeployment           map[string][]deploymentOf
}

func newState(nodes []record) *exportState {
	s := &exportState{
		nodesByID: make(map[string]record, len(nodes)), written: map[uintptr]bool{},
		appsOfRepo: map[string][]*appEntry{}, appsOfDeployment: map[string][]deploymentOf{},
	}
	for _, n := range nodes {
		s.nodesByID[n.str("id")] = n
	}
	return s
}

// identity tells records apart: a node and an edge may share an id.
func identity(r record) uintptr { return reflect.ValueOf(r).Pointer() }

func (s *exportState) markWritten(records ...record) {
	for _, r := range records {
		s.written[identity(r)] = true
	}
}

func (s *exportState) isWritten(r record) bool { return s.written[identity(r)] }

// setOrigin adds who claimed the edge and how sure they were.
func setOrigin(o *object, edge record) {
	o.set("by", author(edge))
	o.set("status", "current")
	o.copyFrom(edge, "confidence")
}

func author(edge record) string {
	prefix, _, _ := strings.Cut(edge.str("source"), ":")
	if by, ok := authorBySource[prefix]; ok {
		return by
	}
	return "agent"
}

func (e *appEntry) addLeftover(group, key string, details object) {
	if len(details) == 0 {
		return
	}
	entries := e.leftovers.byID[group]
	if entries == nil {
		entries = &ordered[object]{}
		e.leftovers.set(group, entries)
	}
	entries.set(key, details)
}

// recordProvenance is for relations whose record has nowhere to say who claimed them, and how sure.
func (e *appEntry) recordProvenance(edge record, details object) {
	var o object
	o.copyFrom(edge, "source")
	o.copyFrom(edge, "confidence")
	for _, field := range details {
		o.set(field.Key, field.Value)
	}
	e.addLeftover("edges", redactID(edge), o)
}

func (s *exportState) findSubjects(nodeID string) []subject {
	if app := s.apps.byID[nodeID]; app != nil {
		return []subject{{app: app}}
	}
	var out []subject
	if _, ok := s.repos.byID[nodeID]; ok {
		for _, app := range s.appsOfRepo[nodeID] {
			out = append(out, subject{app, "repository"})
		}
		return out
	}
	for _, d := range s.appsOfDeployment[nodeID] {
		out = append(out, subject{d.app, "deployment:" + d.name})
	}
	return out
}
