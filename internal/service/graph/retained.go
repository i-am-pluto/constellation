package graph

import (
	"slices"
	"time"

	"constellation/internal/model"
	"constellation/internal/service/query"
)

// retained is the stored links a failed repo has a part in: without its answer they cannot be replaced.
func retained(old []model.GraphLink, apps []model.LoadedApp, failed map[string]string) []model.GraphLink {
	repoOf := make(map[string]string, len(apps))
	for _, a := range apps {
		repoOf[a.Name] = a.Repo
	}
	down := func(key string) bool {
		_, ok := failed[key]
		return ok
	}
	// An end that is no app is a repo key, standing in for the app that could not be told apart.
	end := func(name string) bool {
		if key, app := repoOf[name]; app {
			return down(key)
		}
		return down(name)
	}
	return slices.DeleteFunc(old, func(l model.GraphLink) bool {
		return !end(l.Src) && !end(l.Dst) &&
			!slices.ContainsFunc(l.Evidence, func(e model.Evidence) bool { return down(e.Repo) })
	})
}

// save replaces the stored links. A failed repo keeps its previous ones and loses its head, so it reads as stale.
func (r *indexing) save(x *query.Index, raw []model.RawLink, heads map[string]string) error {
	links := r.appLinks(raw)
	if len(r.failed) > 0 {
		old, err := x.GraphLinks()
		if err != nil {
			return err
		}
		// An app moved to another repo is found there again, while the repo it left still claims its stored link.
		found := links
		for _, kept := range retained(old, r.ctx.Apps, r.failed) {
			if !slices.ContainsFunc(found, func(l model.GraphLink) bool {
				return l.Src == kept.Src && l.Dst == kept.Dst && l.Type == kept.Type && l.Via == kept.Via
			}) {
				links = append(links, kept)
			}
		}
		for key := range r.failed {
			delete(heads, key)
		}
	}
	return x.SaveGraphLinks(links, time.Now(), heads)
}
