package query

import (
	"maps"
	"slices"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

// coverage is how current the links found in code are. A repo is stale when it has no directory, was not indexed or is not at the
// commit that was indexed.
func (x *Index) coverage() (*model.Coverage, error) {
	at, err := x.GraphIndexedAt()
	if err != nil || at == "" {
		return &model.Coverage{Graph: model.GraphNever}, err
	}
	heads, err := x.GraphHeads()
	if err != nil {
		return nil, err
	}
	out := &model.Coverage{Graph: model.GraphFresh, IndexedAt: at}
	// Without workspace.yml the repos are unknown, so none can be said to be current.
	ws := repo.TryReadWorkspace(x.ContextDir)
	if ws == nil {
		out.Graph = model.GraphStale
		return out, nil
	}
	for _, key := range slices.Sorted(maps.Keys(ws.Repos)) {
		head, indexed := heads[key]
		// Without a directory there is no HEAD to compare, so the repo cannot be said to be current.
		if dir := ws.Repos[key].Path; !indexed || dir == "" || head != repo.Head(repo.ResolveRepoPath(x.ContextDir, dir)) {
			out.Graph, out.StaleRepos = model.GraphStale, append(out.StaleRepos, key)
		}
	}
	return out, nil
}
