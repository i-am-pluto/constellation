package legacy

// Turns a dump of the previous graph into context repo files.

func exportDump(d dump) (fileSet, counts, error) {
	var c cleaner
	nodes := c.live(d.nodes, "id")
	edges := c.live(d.edges, "id", "src", "dst")
	categories := map[string]string{}
	for _, t := range d.edgeTypes {
		categories[text(t["name"])] = text(t["category"])
	}
	state := newState(nodes)

	state.importNodes(nodes)
	state.importHosting(edges)
	state.joinInterfaces(state.importRelations(edges, categories))

	files, err := state.render(nodes, edges)
	live := len(nodes) + len(edges)
	return files, counts{
		Written:    len(state.written),
		Unmapped:   live - len(state.written),
		Tombstoned: len(d.nodes) + len(d.edges) - live,
		Redacted:   c.redacted,
	}, err
}
