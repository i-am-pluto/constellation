package query

import (
	"cmp"
	"slices"

	"constellation/internal/model"
)

// hubSize is how many edges in one direction make a node a hub.
const hubSize = 8

const (
	hubOut = "out"
	hubIn  = "in"
)

// collapse replaces the many edges of a node with a hub. A guessed or stale edge stays visible, and
// does not count, so that what is doubtful is never hidden.
func collapse(edges []model.GraphEdge) ([]model.GraphEdge, []model.GraphHub) {
	type side struct{ app, direction string }
	doubtful := func(e model.GraphEdge) bool { return e.Guessed || e.Stale }
	others := map[side][]string{}
	for _, e := range edges {
		if !doubtful(e) {
			from, to := side{e.From, hubOut}, side{e.To, hubIn}
			others[from], others[to] = append(others[from], e.To), append(others[to], e.From)
		}
	}
	var hubs []model.GraphHub
	for s, apps := range others {
		if len(apps) >= hubSize {
			// In order already, as the edges are sorted by their ends.
			hubs = append(hubs, model.GraphHub{App: s.app, Direction: s.direction, Apps: apps})
		}
	}
	slices.SortFunc(hubs, func(a, b model.GraphHub) int {
		return cmp.Or(cmp.Compare(a.App, b.App), cmp.Compare(a.Direction, b.Direction))
	})
	edges = slices.DeleteFunc(edges, func(e model.GraphEdge) bool {
		return !doubtful(e) && (len(others[side{e.From, hubOut}]) >= hubSize || len(others[side{e.To, hubIn}]) >= hubSize)
	})
	return edges, hubs
}
