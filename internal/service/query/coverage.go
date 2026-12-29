package query

import (
	"maps"
	"slices"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

// coverage is how current the links found in code are. A repo is stale when it is not at the commit that was indexed.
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
	if repo.TryReadWorkspace(x.ContextDir) == nil {
		out.Graph = model.GraphStale
		return out, nil
	}
	dirs := repo.RepoDirs(x.ContextDir)
	for _, key := range slices.Sorted(maps.Keys(dirs)) {
		if head, indexed := heads[key]; !indexed || head != repo.Head(dirs[key]) {
			out.Graph, out.StaleRepos = model.GraphStale, append(out.StaleRepos, key)
		}
	}
	return out, nil
}
