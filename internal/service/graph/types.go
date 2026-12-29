package graph

import (
	"constellation/internal/model"
	"constellation/internal/store/codegraph"
)

// linkCollector merges relations that are the same link, keeping the order they were found in.
type linkCollector struct {
	links []model.GraphLink
	at    map[string]int
}

// indexing is one run over a workspace; a repo that fails a step is skipped in the later ones.
type indexing struct {
	run                        codegraph.Exec
	contextDir, prefix         string
	ctx                        model.Context
	repos, wanted, failedOrder []string
	dirs, failed               map[string]string
	indexed                    []string
}
