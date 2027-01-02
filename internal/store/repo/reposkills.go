package repo

import (
	"fmt"
	"os"
	"slices"

	"constellation/internal/model"
)

// Where an entry's file is: in the context repo, or, for a skill that names a repo, in that code repo.
// A repo's own skills are only pointed at: they are never installed, indexed or listed.

// repoSkillDirs is where a code repo keeps its skills, in the order they are tried.
var repoSkillDirs = []string{".claude", ".agents"}

// FindRepoSkill is the skill file of a code repo, so that an entry can point at it instead of a copy.
// False when there is none, it is reached through a link below repoDir, or the name could leave its directory.
func FindRepoSkill(repoDir, name string) (string, bool) {
	// An empty repoDir would be the current directory.
	if repoDir == "" || !model.NamePattern.MatchString(name) {
		return "", false
	}
	for _, dir := range repoSkillDirs {
		at, err := storedPath(repoDir, dir, model.SkillsDir, name, model.SkillFile)
		if err != nil {
			continue
		}
		if stat, err := os.Lstat(at); err == nil && stat.Mode().IsRegular() {
			return at, true
		}
	}
	return "", false
}

// LocateEntry is the entry as it is answered: with its file. dirs is what RepoDirs gives.
func LocateEntry(contextDir string, dirs map[string]string, kind string, e model.Entry) model.LocatedEntry {
	path, found := "", false
	if e.Repo != "" {
		path, found = FindRepoSkill(dirs[e.Repo], e.Skill)
	} else if item := FindItem(contextDir, kind, e.Name(kind)); item != nil {
		path, found = item.Path, true
	}
	return model.LocatedEntry{Entry: e, Path: path, Missing: !found}
}

// repoSet is the code repos as `check` needs them. known is nil when workspace.yml cannot be read.
type repoSet struct {
	known map[string]model.RepoRef
	dirs  map[string]string
}

func workspaceBroken(ctx model.Context) bool {
	return slices.ContainsFunc(ctx.Problems, func(p model.Problem) bool { return p.File == model.WorkspaceFile })
}

// entryProblem is what is wrong with the file behind an entry; the message is empty when nothing is.
// A repo that is not on this machine says nothing about its skills.
func (r repoSet) entryProblem(contextDir, kind string, e model.Entry) (code, message string) {
	name := e.Name(kind)
	if e.Repo == "" {
		if FindItem(contextDir, kind, name) == nil {
			return "", fmt.Sprintf("%s %q has no %s", kind, name, itemFile(kind, name))
		}
		return "", ""
	}
	if _, known := r.known[e.Repo]; !known {
		if r.known == nil {
			return "", ""
		}
		return codeUnknownRepo, fmt.Sprintf("skill %q names a repo that is not in %s", name, model.WorkspaceFile)
	}
	dir := r.dirs[e.Repo]
	if _, found := FindRepoSkill(dir, name); found || !isDir(dir) {
		return "", ""
	}
	return "", fmt.Sprintf("skill %q has no %s/%s or %s/%s in repo %s",
		name, repoSkillDirs[0], itemFile(kind, name), repoSkillDirs[1], itemFile(kind, name), e.Repo)
}
