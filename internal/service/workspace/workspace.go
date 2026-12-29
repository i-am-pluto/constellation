// Package workspace is the context repo as a whole: finding it, creating it, checking and listing it.
package workspace

import (
	"os"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// Dir is the context repo to use: the given one, else the one this user or the current directory points at.
func Dir(explicit string) (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}
	dir := repo.ResolveContextDir(explicit, cwd)
	if dir == "" {
		return "", model.Errorf(model.CodeUnavailable, "No context repo. Run: %s init <dir>", shared.CLIName)
	}
	return dir, nil
}

// Init creates a context repo and points this user at it.
func Init(dir string, force bool) (string, error) { return repo.Init(dir, force) }

// Check reports unreadable, unusable and missing files.
func Check(dir string) ([]model.Problem, error) {
	if err := repo.RequireWorkspaceFile(dir); err != nil {
		return nil, err
	}
	ctx, err := repo.Load(dir)
	if err != nil {
		return nil, err
	}
	problems, err := repo.ItemProblems(dir, ctx)
	if err != nil {
		return nil, err
	}
	content, err := repo.ContentProblems(dir, ctx)
	if err != nil {
		return nil, err
	}
	problems = append(problems, content...)
	return append(ctx.Problems, problems...), nil
}

// Items lists every skill, agent or plugin the context repo stores.
func Items(dir, kind string) ([]model.ListedItem, error) {
	if err := repo.RequireWorkspaceFile(dir); err != nil {
		return nil, err
	}
	return repo.ListItems(dir, kind)
}
