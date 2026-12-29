package query

import (
	"errors"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// locate is the deepest repo holding the directory, and the directory's path relative to it.
func locate(directory string, dirs map[string]string) (key, path string, ok bool) {
	here, err := shared.RealPath(directory)
	if err != nil {
		return "", "", false
	}
	for _, name := range slices.Sorted(func(yield func(string) bool) {
		for k := range dirs {
			if !yield(k) {
				return
			}
		}
	}) {
		root, err := shared.RealPath(dirs[name])
		if err != nil {
			continue
		}
		rel, err := filepath.Rel(root, here)
		if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			continue
		}
		if rel == "." {
			rel = ""
		}
		if !ok || len(rel) < len(path) {
			key, path, ok = name, rel, true
		}
	}
	return key, path, ok
}

// place is the repo holding a directory. A linked worktree counts as its main checkout.
func place(directory string, dirs map[string]string) (key, path string, ok bool) {
	if main, linked := repo.MainCheckout(directory); linked {
		if key, path, ok = locate(main, dirs); ok {
			return key, path, ok
		}
	}
	return locate(directory, dirs)
}

// AppAt is the app a command was given: "." is the app of the directory, and stays "." when there is none.
func (x *Index) AppAt(name, directory string) (string, error) {
	if name != "." {
		return name, nil
	}
	err := x.Snapshot(func() error {
		key, path, ok := place(directory, repo.RepoDirs(x.ContextDir))
		if !ok {
			return nil
		}
		apps, err := x.Apps()
		if err != nil {
			return err
		}
		// An app whose file does not parse still owns its directory, so that the answer says why.
		broken, err := x.brokenApps(apps)
		if err != nil {
			return err
		}
		apps = append(apps, broken...)
		owner := AppOwningFile(apps, key, filepath.ToSlash(path))
		brokenOwner, err := x.brokenAppFile(owner)
		if brokenOwner != "" || slices.ContainsFunc(apps, func(a model.App) bool { return a.Name == owner }) {
			name = owner
		}
		return err
	})
	return name, err
}

var (
	repoLine = regexp.MustCompile(`(?m)^repo:[ \t]*["']?([^"'\s#]+)`)
	pathLine = regexp.MustCompile(`(?m)^path:[ \t]*["']?([^"'\s#]+)`)
)

// brokenApps is what can still be told about the app files that were not loaded: name, repo and path.
func (x *Index) brokenApps(loaded []model.App) ([]model.App, error) {
	files, err := repo.ListContextMarkdown(x.ContextDir, model.AppsDir)
	if errors.Is(err, repo.ErrLink) {
		return nil, nil
	}
	var out []model.App
	for _, file := range files {
		app := model.App{Name: strings.TrimSuffix(path.Base(file), model.MarkdownExt)}
		if slices.ContainsFunc(loaded, func(a model.App) bool { return a.Name == app.Name }) {
			continue
		}
		text, readErr := repo.ReadStored(x.ContextDir, file)
		if readErr != nil {
			continue
		}
		if m := repoLine.FindSubmatch(text); m != nil {
			app.Repo = string(m[1])
		}
		if m := pathLine.FindSubmatch(text); m != nil {
			p := string(m[1])
			app.Path = &p
		}
		out = append(out, app)
	}
	return out, err
}

// Here says which app a directory belongs to.
func (x *Index) Here(directory string) (out model.Here, err error) {
	out.Context = x.ContextDir
	err = x.Snapshot(func() error {
		key, path, ok := place(directory, repo.RepoDirs(x.ContextDir))
		apps, err := x.Apps()
		if err != nil {
			return err
		}
		if ok {
			out.Repo = &key
			owner := AppOwningFile(apps, key, filepath.ToSlash(path))
			if slices.ContainsFunc(apps, func(a model.App) bool { return a.Name == owner }) {
				out.App = &owner
			}
		}
		out.Warnings, err = x.warnings()
		return err
	})
	return out, err
}
