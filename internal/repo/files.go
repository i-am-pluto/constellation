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
		if strings.HasSuffix(e.Name(), MarkdownExt) {
			names = append(names, e.Name())
		}
	}
	return names, nil
}

// ListContextMarkdown is the relative paths of the visible markdown files in one context subdirectory.
func ListContextMarkdown(contextDir, subdir string) ([]string, error) {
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
const parserVersion = "3"

// Fingerprint changes whenever a file Load reads is added, removed or edited.
func Fingerprint(contextDir string) (string, error) {
	files := []string{WorkspaceFile}
	for _, subdir := range ContextSubdirs {
		found, err := ListContextMarkdown(contextDir, subdir)
		if err != nil {
			return "", err
		}
		files = append(files, found...)
	}
	stamps := []string{}
	for _, file := range files {
		if stat, err := os.Stat(filepath.Join(contextDir, file)); err == nil {
			stamps = append(stamps, fmt.Sprintf("%s:%d:%d", file, stat.ModTime().UnixNano(), stat.Size()))
		}
	}
	slices.Sort(stamps)
	return shared.SHA256Hex(strings.Join(append([]string{parserVersion}, stamps...), "\n")), nil
}

// Task is one `tasks/<id>.md` file. A task with no Status is in the board's first column.
type Task struct {
	ID, Title, Status string
	Apps              []string
	Body              string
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
	return strings.TrimSuffix(path.Base(file), MarkdownExt)
}

// ParseTask reads a task file. The fields are its whole frontmatter, so rewriting it keeps what is unknown here.
func ParseTask(file, text string) (task Task, fields []Field, err error) {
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
	task = Task{ID: strings.TrimSuffix(path.Base(file), MarkdownExt), Title: noteTitle(file, raw, body), Body: body}
	optional(raw, "status", "", readString, &task.Status)
	task.Apps = readList(raw["apps"], "apps", readString)
	return task, fields, nil
}

func RenderTask(fields []Field, body string) (string, error) {
	yml, err := ToYAML(fields)
	return "---\n" + yml + "---\n" + body, err
}
