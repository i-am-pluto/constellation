package graph

// Indexes the repos, links them, and replaces the stored graph links with what every repo of this workspace
// calls. Any failure keeps the previous links, so a partial run never reads as "no callers".

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"regexp"
	"slices"
	"strings"
	"time"

	"constellation/internal/index"
	"constellation/internal/repo"
	"constellation/internal/shared"
)

const (
	hashLength   = 8
	httpRelation = "CROSS_HTTP_CALLS"
)

var repoKey = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)

// projectPrefix: projects are named per context repo, so two workspaces do not overwrite each other's graph.
func projectPrefix(contextDir string) (string, error) {
	real, err := shared.RealPath(contextDir)
	if err != nil {
		return "", err
	}
	return shared.CLIName + "-" + shared.SHA256Hex(real)[:hashLength] + "-", nil
}

func ProjectName(contextDir, key string) (string, error) {
	prefix, err := projectPrefix(contextDir)
	return prefix + key, err
}

// linkCollector merges relations that are the same link, keeping the order they were found in.
type linkCollector struct {
	links []index.GraphLink
	at    map[string]int
}

func (c *linkCollector) add(src, dst, linkType, via string, evidence repo.Evidence) {
	key, _ := json.Marshal([]string{src, dst, linkType, via})
	i, known := c.at[string(key)]
	if !known {
		i = len(c.links)
		c.at[string(key)] = i
		c.links = append(c.links, index.GraphLink{Src: src, Dst: dst, Type: linkType, Via: via, Evidence: []repo.Evidence{}})
	}
	if !slices.ContainsFunc(c.links[i].Evidence, evidence.Same) {
		c.links[i].Evidence = append(c.links[i].Evidence, evidence)
	}
}

func relationType(relation string) string {
	if relation == httpRelation {
		return repo.DefaultLinkType
	}
	return strings.ToLower(strings.TrimPrefix(relation, "CROSS_"))
}

// ToGraphLinks turns repo-to-repo relations from the tool into app-to-app links with evidence.
func ToGraphLinks(raw []RawLink, prefix string, apps []repo.App) []index.GraphLink {
	collected := linkCollector{links: []index.GraphLink{}, at: map[string]int{}}
	for _, r := range raw {
		from, ok1 := strings.CutPrefix(r.FromProject, prefix)
		to, ok2 := strings.CutPrefix(r.ToProject, prefix)
		if !ok1 || !ok2 {
			continue
		}
		src, dst := index.AppOwningFile(apps, from, r.FromPath), index.AppOwningFile(apps, to, r.ToPath)
		if src == dst {
			continue
		}
		evidence := repo.Evidence{Repo: from, Path: r.FromPath}
		if r.FromLine > 0 {
			line := r.FromLine
			evidence.Line = &line
		}
		collected.add(src, dst, relationType(r.Relation), r.Route, evidence)
	}
	return collected.links
}

type Failure struct {
	Repo  string `json:"repo"`
	Error string `json:"error"`
}

type Result struct {
	Indexed []string  `json:"indexed"`
	Failed  []Failure `json:"failed"`
	Links   int       `json:"links"`
}

// indexing is one run over a workspace; a repo that fails a step is skipped in the later ones.
type indexing struct {
	run                        Exec
	contextDir, prefix         string
	ctx                        repo.Context
	repos, wanted, failedOrder []string
	dirs, failed               map[string]string
	indexed                    []string
}

func newIndexing(contextDir string, run Exec, only []string) (*indexing, error) {
	ctx, err := loadIndexable(contextDir)
	if err != nil {
		return nil, err
	}
	prefix, err := projectPrefix(contextDir)
	if err != nil {
		return nil, err
	}
	r := &indexing{run: run, contextDir: contextDir, prefix: prefix, ctx: ctx, repos: ctx.Workspace.RepoKeys,
		dirs: map[string]string{}, failed: map[string]string{}, indexed: []string{}}
	r.wanted = r.repos
	if len(only) > 0 {
		r.wanted = nil
		for _, key := range only {
			if !slices.Contains(r.wanted, key) {
				r.wanted = append(r.wanted, key)
			}
		}
	}
	return r, nil
}

func (r *indexing) fail(key string, err error) {
	r.failedOrder = append(r.failedOrder, key)
	r.failed[key] = err.Error()
}

// attempt runs one step for every key that has not failed yet.
func (r *indexing) attempt(keys []string, work func(key string) error) {
	for _, key := range keys {
		if _, failed := r.failed[key]; failed {
			continue
		}
		if err := work(key); err != nil {
			r.fail(key, err)
		}
	}
}

func (r *indexing) findDirs() {
	for _, key := range r.wanted {
		if !slices.Contains(r.repos, key) {
			r.fail(key, errors.New("not a repo in "+repo.WorkspaceFile))
		}
	}
	r.attempt(r.repos, func(key string) (err error) {
		r.dirs[key], err = checkedRepoDir(r.contextDir, key, r.ctx.Workspace.Repos[key].Path)
		return err
	})
}

func (r *indexing) indexRepos() {
	r.attempt(r.wanted, func(key string) error {
		if err := indexProject(r.run, r.dirs[key], r.prefix+key); err != nil {
			return err
		}
		r.indexed = append(r.indexed, key)
		return nil
	})
}

// linkRepos targets only this workspace's projects, not '*': the tool keeps one target per call, so an
// unrelated project serving the same route (another clone, say) would silently take the link.
func (r *indexing) linkRepos() {
	r.attempt(r.repos, func(key string) error {
		var targets []string
		for _, other := range r.repos {
			if other != key {
				targets = append(targets, r.prefix+other)
			}
		}
		if len(targets) == 0 {
			return nil
		}
		return linkProject(r.run, r.dirs[key], r.prefix+key, targets)
	})
}

func (r *indexing) queryLinks() (raw []RawLink) {
	r.attempt(r.repos, func(key string) error {
		links, err := queryCrossLinks(r.run, r.prefix+key)
		raw = append(raw, links...)
		return err
	})
	return raw
}

// appLinks keeps the relations between this workspace's repos and turns them into links between apps.
func (r *indexing) appLinks(raw []RawLink) []index.GraphLink {
	ours := func(project string) bool {
		key, ok := strings.CutPrefix(project, r.prefix)
		return ok && slices.Contains(r.repos, key)
	}
	raw = slices.DeleteFunc(raw, func(l RawLink) bool { return !ours(l.FromProject) || !ours(l.ToProject) })
	apps := make([]repo.App, len(r.ctx.Apps))
	for i, a := range r.ctx.Apps {
		apps[i] = a.App
	}
	return ToGraphLinks(raw, r.prefix, apps)
}

func (r *indexing) failures() []Failure {
	failures := []Failure{}
	for _, key := range r.failedOrder {
		failures = append(failures, Failure{key, r.failed[key]})
	}
	return failures
}

// Index re-indexes only the given repos (all when none are given); all are still linked and queried.
func Index(x *index.Index, run Exec, only []string) (result Result, err error) {
	r, err := newIndexing(x.ContextDir, run, only)
	if err != nil {
		return result, err
	}
	r.findDirs()
	r.indexRepos()
	r.linkRepos()
	raw := r.queryLinks()
	if len(r.failed) == 0 {
		if err := x.SaveGraphLinks(r.appLinks(raw), time.Now()); err != nil {
			return result, err
		}
	}
	result.Indexed, result.Failed = r.indexed, r.failures()
	result.Links, err = x.CountGraphLinks()
	return result, err
}

// loadIndexable: repos are turned into app names, so an unreadable app file would store links under the wrong app.
func loadIndexable(contextDir string) (repo.Context, error) {
	ctx, err := repo.Load(contextDir)
	if err != nil {
		return ctx, err
	}
	for _, p := range ctx.Problems {
		if p.File == repo.WorkspaceFile || strings.HasPrefix(p.File, repo.AppsDir+"/") {
			return ctx, fmt.Errorf("%s: %s; fix it, then index again", p.File, p.Message)
		}
	}
	if len(ctx.Workspace.Repos) == 0 {
		return ctx, errors.New(repo.WorkspaceFile + " has no repos to index")
	}
	return ctx, nil
}

func checkedRepoDir(contextDir, key, path string) (string, error) {
	if !repoKey.MatchString(key) {
		return "", errors.New(`repo key may only use letters, digits, ".", "_" and "-"`)
	}
	if path == "" {
		return "", fmt.Errorf("no path for repo %s", key)
	}
	dir := repo.ResolveRepoPath(contextDir, path)
	if stat, err := os.Stat(dir); err != nil || !stat.IsDir() {
		return "", fmt.Errorf("no path for repo %s: %s is not a directory", key, dir)
	}
	return dir, nil
}
