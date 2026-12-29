package index

import (
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

type Here struct {
	App   *string  `json:"app"`
	Repo  *string  `json:"repo"`
	Notes []string `json:"notes"`
}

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

// Here says which app a directory belongs to.
func (x *Index) Here(directory string) (out Here, err error) {
	err = x.snapshot(func() error {
		key, path, ok := locate(directory, repo.RepoDirs(x.ContextDir))
		apps, err := x.storedApps("SELECT data FROM apps")
		if err != nil {
			return err
		}
		if ok {
			out.Repo = &key
			owner := AppOwningFile(apps, key, filepath.ToSlash(path))
			if slices.ContainsFunc(apps, func(a repo.App) bool { return a.Name == owner }) {
				out.App = &owner
			}
		}
		out.Notes, err = x.notes()
		return err
	})
	return out, err
}
