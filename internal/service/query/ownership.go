package query

import (
	"path"
	"strings"

	"constellation/internal/model"
)

// cleanDir is a clean repo-relative directory; "" is the repo root.
func cleanDir(p string) string {
	cleaned := strings.Trim(path.Clean(p+"/"), "/")
	if cleaned == "." {
		return ""
	}
	return cleaned
}

// AppOwningFile is the app with the deepest `path` holding the file, else the repo's only app,
// else the repo key itself.
func AppOwningFile(apps []model.App, key, file string) string {
	var inRepo []model.App
	for _, a := range apps {
		if a.Repo == key {
			inRepo = append(inRepo, a)
		}
	}
	best, bestLength := "", -1
	for _, a := range inRepo {
		if a.Path == nil {
			continue
		}
		dir := cleanDir(*a.Path)
		if len(dir) > bestLength && (dir == "" || file == dir || strings.HasPrefix(file, dir+"/")) {
			best, bestLength = a.Name, len(dir)
		}
	}
	switch {
	case best != "":
		return best
	case len(inRepo) == 1:
		return inRepo[0].Name
	}
	return key
}
