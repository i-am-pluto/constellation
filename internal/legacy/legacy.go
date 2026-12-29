// Package legacy exports the graph of the previous (Python) app as context repo files.
// Records keep their old ids under `legacy`.
package legacy

import (
	"fmt"
	"os"
	"path/filepath"

	"constellation/internal/repo"
)

type counts struct {
	Written    int `json:"written"`
	Unmapped   int `json:"unmapped"`
	Tombstoned int `json:"tombstoned"`
	Redacted   int `json:"redacted"`
}

type result struct {
	counts
	// Kept: some may be written by hand. The rest describe what is gone and should be removed by a person.
	Leftover []string `json:"leftover,omitempty"`
}

// Run reads the dump from `input`, or from the database in `container` when input is empty,
// and writes it under outDir. It returns what `export-legacy` prints.
func Run(outDir, input, container string, force bool) (any, error) {
	var d dump
	var err error
	if input != "" {
		d, err = readInput(input)
	} else {
		d, err = readContainer(container)
	}
	if err != nil {
		return nil, err
	}
	files, count, err := exportDump(d)
	if err != nil {
		return nil, err
	}
	leftover, err := writeExport(outDir, files, force)
	if err != nil {
		return nil, err
	}
	return result{count, leftover}, nil
}

// fileSet is the files to write, keyed by relative path, in the order they were rendered.
type fileSet struct {
	names   []string
	content map[string]string
}

func (f *fileSet) add(name, content string) {
	f.names = append(f.names, name)
	f.content[name] = content
}

// The untouched `workspace.yml` of `cstl init` holds nothing worth keeping.
func isBlankWorkspace(name, file string) (bool, error) {
	if name != repo.WorkspaceFile {
		return false, nil
	}
	text, err := os.ReadFile(file)
	return string(text) == repo.EmptyWorkspace, err
}

func assertNothingToOverwrite(outDir string, files fileSet) error {
	apps := filepath.Join(outDir, repo.AppsDir)
	existing, err := repo.ListMarkdownFiles(apps)
	if err != nil {
		return err
	}
	if len(existing) > 0 {
		return fmt.Errorf("%s already has app files; pass --force to overwrite", apps)
	}
	for _, name := range files.names {
		file := filepath.Join(outDir, name)
		if _, err := os.Stat(file); err != nil {
			continue
		}
		blank, err := isBlankWorkspace(name, file)
		if err != nil {
			return err
		}
		if !blank {
			return fmt.Errorf("%s already exists; pass --force to overwrite", file)
		}
	}
	return nil
}

// writeExport writes the files under outDir. Without `overwrite` it refuses a directory with apps, or with
// any file it would replace. Nothing is deleted: it returns the app and task files already there that were
// not written now.
func writeExport(outDir string, files fileSet, overwrite bool) ([]string, error) {
	if !overwrite {
		if err := assertNothingToOverwrite(outDir, files); err != nil {
			return nil, err
		}
	}
	for _, name := range files.names {
		file := filepath.Join(outDir, name)
		if err := os.MkdirAll(filepath.Dir(file), 0o777); err != nil {
			return nil, err
		}
		if err := os.WriteFile(file, []byte(files.content[name]), 0o666); err != nil {
			return nil, err
		}
	}
	var leftover []string
	for _, subdir := range []string{repo.AppsDir, repo.TasksDir} {
		names, err := repo.ListMarkdownFiles(filepath.Join(outDir, subdir))
		if err != nil {
			return nil, err
		}
		for _, name := range names {
			relative := subdir + "/" + name
			if _, written := files.content[relative]; !written {
				leftover = append(leftover, relative)
			}
		}
	}
	return leftover, nil
}
