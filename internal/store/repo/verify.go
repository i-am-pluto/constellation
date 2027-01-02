package repo

import (
	"bytes"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"

	"constellation/internal/model"
)

// Whether the files an app cites are still there. Nothing here quotes what a cited file says.

const (
	codeMissingEvidence = "missing_evidence"
	codeStaleEvidence   = "stale_evidence"
	codeMissingDoc      = "missing_doc"

	// Larger files are not read.
	maxEvidenceBytes = 2 << 20

	leavesRepo  = "must be a relative path that stays inside the repo"
	throughLink = "is reached through a link; links are not followed"
)

// isDir says whether a repo is on this machine.
func isDir(dir string) bool {
	stat, err := os.Stat(dir)
	return err == nil && stat.IsDir()
}

// repoFile is the file at path in the repo `key`. stat is nil, and why is empty, when that repo is not
// on this machine; why says what keeps the path from being opened.
func repoFile(dirs map[string]string, key, path string) (at string, stat fs.FileInfo, why string) {
	dir, ok := dirs[key]
	if !ok {
		return "", nil, ""
	}
	if !isDir(dir) {
		return "", nil, ""
	}
	if !filepath.IsLocal(path) {
		return "", nil, leavesRepo
	}
	at, err := storedPath(dir, strings.Split(path, "/")...)
	if err == nil {
		stat, err = os.Lstat(at)
	}
	switch {
	case errors.Is(err, ErrLink):
		return "", nil, throughLink
	case err != nil:
		return "", nil, "no file at this path in the repo"
	}
	return at, stat, ""
}

// UnsafeDocPath says why a doc path must not be opened, by the rule `check` applies; empty when it may be.
// dir is the app's repo, "" when it is not on this machine. A missing file is not unsafe.
func UnsafeDocPath(dir, path string) string {
	if !filepath.IsLocal(path) {
		return leavesRepo
	}
	if dir == "" {
		return ""
	}
	// Cleaned as it is when joined to dir, so a `..` cannot hide a link.
	if _, err := storedPath(dir, strings.Split(filepath.Clean(path), string(filepath.Separator))...); errors.Is(err, ErrLink) {
		return throughLink
	}
	return ""
}

// VerifyEvidence says what is wrong with the place e cites. Both are empty when nothing is, when its repo
// is not on this machine, and when the file is too large to read.
func VerifyEvidence(dirs map[string]string, e model.Evidence) (code, message string) {
	at, stat, why := repoFile(dirs, e.Repo, e.Path)
	switch {
	case why != "":
		return codeMissingEvidence, "path: " + why
	case stat == nil:
		return "", ""
	case !stat.Mode().IsRegular():
		return codeMissingEvidence, "path: is not a regular file"
	case stat.Size() > maxEvidenceBytes || e.Line == nil && e.Text == "":
		return "", ""
	}
	data, err := os.ReadFile(at)
	if err != nil {
		return codeMissingEvidence, "path: cannot be read"
	}
	want := []byte(strings.TrimSpace(e.Text))
	number, found := 0, 0
	for line := range bytes.Lines(data) {
		number++
		if !bytes.Contains(line, want) {
			continue
		}
		if e.Line == nil || number == *e.Line {
			return "", ""
		}
		if found == 0 && len(want) > 0 {
			found = number
		}
	}
	switch {
	case found != 0:
		return codeStaleEvidence, fmt.Sprintf("the cited text is not on this line; it moved to line %d", found)
	case len(want) > 0:
		return codeStaleEvidence, "the cited text is not in the file"
	}
	return codeStaleEvidence, "the file has no such line"
}

// evidence reports what no longer holds of what backs the claim at field.
func (f *findings) evidence(dirs map[string]string, file, field string, evidence []model.Evidence) {
	for i, e := range evidence {
		if code, message := VerifyEvidence(dirs, e); code != "" {
			f.add(code, file, fmt.Sprintf("%s.evidence[%d]", field, i), message)
		}
	}
}

// doc reports a doc path that does not lead to a file or directory of the app's repo.
func (f *findings) doc(dirs map[string]string, file, field, repoKey, path string) {
	// A path that leaves the repo is wrong on every machine.
	why := leavesRepo
	if filepath.IsLocal(path) {
		_, _, why = repoFile(dirs, repoKey, path)
	}
	if why != "" {
		f.add(codeMissingDoc, file, field, why)
	}
}

// freshness reports the evidence and docs that the repos on this machine no longer back.
func (f *findings) freshness(dirs map[string]string, apps []model.LoadedApp) {
	for _, app := range apps {
		for i, link := range app.Links {
			f.evidence(dirs, app.File, fmt.Sprintf("links[%d]", i), link.Evidence)
		}
		for i, c := range app.Connections {
			f.evidence(dirs, app.File, fmt.Sprintf("connections[%d]", i), c.Evidence)
		}
		if app.Placement != nil {
			f.evidence(dirs, app.File, "placement", app.Placement.Evidence)
		}
		for i, fact := range app.Facts {
			f.evidence(dirs, app.File, fmt.Sprintf("facts[%d]", i), fact.Evidence)
		}
		for i, doc := range app.Docs {
			if doc.Path != "" {
				f.doc(dirs, app.File, fmt.Sprintf("docs[%d].path", i), app.Repo, doc.Path)
			}
		}
	}
}
