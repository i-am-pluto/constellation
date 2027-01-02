// Package repo reads and writes the files of a context repo.
package repo

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// ListMarkdownFiles is the sorted markdown file names in a directory. A missing directory is empty.
func ListMarkdownFiles(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var names []string
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), model.MarkdownExt) {
			names = append(names, e.Name())
		}
	}
	return names, nil
}

// ListContextMarkdown is the relative paths of the visible markdown files in one context subdirectory.
// A linked subdirectory is ErrLink; linked files are listed, and refused when read.
func ListContextMarkdown(contextDir, subdir string) ([]string, error) {
	if _, err := storedPath(contextDir, subdir); errors.Is(err, ErrLink) {
		return nil, fmt.Errorf("%s: %w", subdir, err)
	}
	names, err := ListMarkdownFiles(filepath.Join(contextDir, subdir))
	var files []string
	for _, name := range names {
		if !strings.HasPrefix(name, ".") {
			files = append(files, subdir+"/"+name)
		}
	}
	return files, err
}

// Raise when files are read differently, so an index built by an older version is rebuilt.
const parserVersion = "15"

// Fingerprint changes whenever an indexed file is added, removed or edited.
func Fingerprint(contextDir string) (string, error) {
	files, err := itemFiles(contextDir)
	if err != nil {
		return "", err
	}
	files = append(files, model.WorkspaceFile, model.EnvironmentFile)
	for _, subdir := range model.ContextSubdirs {
		found, err := ListContextMarkdown(contextDir, subdir)
		if errors.Is(err, ErrLink) {
			// Nothing is read from it, but Load reports it.
			found = []string{subdir}
		} else if err != nil {
			return "", err
		}
		files = append(files, found...)
	}
	stamps := []string{}
	for _, file := range files {
		if stat, err := os.Lstat(filepath.Join(contextDir, file)); err == nil {
			stamps = append(stamps, fmt.Sprintf("%s:%d:%d", file, stat.ModTime().UnixNano(), stat.Size()))
		}
	}
	slices.Sort(stamps)
	return shared.SHA256Hex(strings.Join(append([]string{parserVersion}, stamps...), "\n")), nil
}

var firstHeading = regexp.MustCompile(`(?m)^#[ \t]+(.+?)[ \t]*\r?$`)

// noteTitle is the frontmatter `title`, else the first heading, else the file name.
func noteTitle(file string, data any, body string) string {
	if m, ok := data.(map[string]any); ok {
		if title, ok := m["title"].(string); ok && title != "" {
			return title
		}
	}
	if heading := firstHeading.FindStringSubmatch(body); heading != nil {
		return heading[1]
	}
	return strings.TrimSuffix(path.Base(file), model.MarkdownExt)
}

// ParseTask reads a task file. The fields are its whole frontmatter, so rewriting it keeps what is unknown here.
func ParseTask(file, text string) (task model.Task, fields []model.Field, err error) {
	defer catch(&err)
	node, present, body, err := splitFrontmatter(text)
	check(err)
	var data any
	if present {
		data, err = (&converter{}).value(node)
		check(err)
	}
	raw := map[string]any{}
	if data != nil {
		raw = readMap(data, "frontmatter")
	}
	fields, err = orderedFields(node)
	check(err)
	task = model.Task{ID: strings.TrimSuffix(path.Base(file), model.MarkdownExt), Title: noteTitle(file, raw, body), Body: body}
	optional(raw, "status", "", readString, &task.Status)
	optional(raw, "claimed_by", "", readString, &task.ClaimedBy)
	optional(raw, "claimed_at", "", readString, &task.ClaimedAt)
	task.Apps = readList(raw["apps"], "apps", readString)
	return task, fields, nil
}

func RenderTask(fields []model.Field, body string) (string, error) {
	yml, err := ToYAML(fields)
	return "---\n" + yml + "---\n" + body, err
}
