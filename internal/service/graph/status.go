package graph

import (
	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/store/codegraph"
)

// IndexRepos runs Index with the installed codebase-memory-mcp.
func IndexRepos(x *query.Index, repos []string) (model.GraphResult, error) {
	run, err := codegraph.Connect(codegraph.DefaultTimeout)
	if err != nil {
		return model.GraphResult{}, model.Errorf(model.CodeUnavailable, "%v", err)
	}
	return Index(x, run, repos)
}

// Status is the code graph binary, the last index and the link count.
func Status(x *query.Index) (out model.GraphStatus, err error) {
	// The pinned version when the binary can be run, else why it cannot.
	if _, probe := codegraph.Connect(codegraph.DefaultTimeout); probe != nil {
		out.Error = probe.Error()
	} else {
		version := codegraph.Version
		out.Version = &version
	}
	at, err := x.GraphIndexedAt()
	if err != nil {
		return out, err
	}
	if at != "" {
		out.GraphIndexedAt = &at
	}
	out.Links, err = x.CountGraphLinks()
	return out, err
}
