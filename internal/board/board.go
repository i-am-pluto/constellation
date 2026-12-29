// Package board is the task board and the connection roles: the parts of a context repo the CLI writes.
// Writes run inside an index transaction, so two processes on one machine cannot claim the same task
// or take the same id.
package board

import (
	"cmp"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"constellation/internal/index"
	"constellation/internal/repo"
	"constellation/internal/shared"
)

var numberedID = regexp.MustCompile(`^T-(\d+)$`)

// Task is a task as the board shows it: always in a column.
type Task struct {
	ID     string   `json:"id"`
	Title  string   `json:"title"`
	Status string   `json:"status"`
	Apps   []string `json:"apps"`
	Body   string   `json:"body"`
}

type Summary struct {
	ID     string   `json:"id"`
	Title  string   `json:"title"`
	Status string   `json:"status"`
	Apps   []string `json:"apps"`
}

type TaskAnswer struct {
	Task Task `json:"task"`
}

type ListAnswer struct {
	Statuses []string  `json:"statuses"`
	Tasks    []Summary `json:"tasks"`
	Notes    []string  `json:"notes"`
}

func taskFile(id string) string { return repo.TasksDir + "/" + id + repo.MarkdownExt }

func taskIDs(dir string) ([]string, error) {
	files, err := repo.ListContextMarkdown(dir, repo.TasksDir)
	for i, f := range files {
		files[i] = strings.TrimSuffix(filepath.Base(f), repo.MarkdownExt)
	}
	return files, err
}

func readTask(dir, id string) (repo.Task, []repo.Field, error) {
	text, err := os.ReadFile(filepath.Join(dir, taskFile(id)))
	if err != nil {
		return repo.Task{}, nil, err
	}
	return repo.ParseTask(taskFile(id), string(text))
}

// requireTask matches the id against the files there are, so it can never reach outside `tasks/`.
func requireTask(dir, id string) (repo.Task, []repo.Field, error) {
	ids, err := taskIDs(dir)
	if err != nil {
		return repo.Task{}, nil, err
	}
	if !slices.Contains(ids, id) {
		return repo.Task{}, nil, fmt.Errorf("no task %q. Run: %s tasks", id, shared.CLIName)
	}
	task, fields, err := readTask(dir, id)
	if err != nil {
		err = fmt.Errorf("%s: %w", taskFile(id), err)
	}
	return task, fields, err
}

func writeTask(dir, id string, fields []repo.Field, body string) error {
	text, err := repo.RenderTask(fields, body)
	if err != nil {
		return err
	}
	return shared.WriteFileAtomically(filepath.Join(dir, taskFile(id)), text)
}

func setField(fields []repo.Field, key string, value any) []repo.Field {
	for i := range fields {
		if fields[i].Key == key {
			fields[i].Value = value
			return fields
		}
	}
	return append(fields, repo.Field{Key: key, Value: value})
}

func readStatuses(dir string) ([]repo.BoardStatus, error) {
	ws, err := repo.ReadWorkspace(dir)
	if err != nil {
		return nil, err
	}
	return repo.BoardStatuses(ws), nil
}

func statusNames(statuses []repo.BoardStatus) []string {
	names := make([]string, len(statuses))
	for i, s := range statuses {
		names[i] = s.Name
	}
	return names
}

func statusAt(statuses []repo.BoardStatus, name string) (int, error) {
	i := slices.IndexFunc(statuses, func(s repo.BoardStatus) bool { return s.Name == name })
	if i < 0 {
		return i, fmt.Errorf("status must be one of %s", strings.Join(statusNames(statuses), ", "))
	}
	return i, nil
}

func place(t repo.Task, statuses []repo.BoardStatus) Task {
	return Task{t.ID, t.Title, cmp.Or(t.Status, statuses[0].Name), t.Apps, t.Body}
}

func requireApp(names index.AppNames, name string) (string, error) {
	if slug, ok := names.Resolve(name); ok {
		return slug, nil
	}
	message := fmt.Sprintf("no app %q", name)
	if suggestions := names.Suggest(name); len(suggestions) > 0 {
		message += ". Did you mean: " + strings.Join(suggestions, ", ")
	}
	return "", errors.New(message)
}

// naturalCompare orders digit runs by their value, so T-2 comes before T-10.
func naturalCompare(a, b string) int {
	digits := func(s string) int {
		n := 0
		for n < len(s) && s[n] >= '0' && s[n] <= '9' {
			n++
		}
		return n
	}
	for a != "" && b != "" {
		x, y := digits(a), digits(b)
		if x > 0 && y > 0 {
			m, n := strings.TrimLeft(a[:x], "0"), strings.TrimLeft(b[:y], "0")
			if c := cmp.Or(cmp.Compare(len(m), len(n)), cmp.Compare(m, n)); c != 0 {
				return c
			}
			a, b = a[x:], b[y:]
			continue
		}
		if c := cmp.Compare(strings.ToLower(a[:1]), strings.ToLower(b[:1])); c != 0 {
			return c
		}
		a, b = a[1:], b[1:]
	}
	return cmp.Compare(len(a), len(b))
}

// readAll is every readable task, and how many files are not.
func readAll(dir string, statuses []repo.BoardStatus) (all []Task, unreadable int, err error) {
	ids, err := taskIDs(dir)
	for _, id := range ids {
		task, _, readErr := readTask(dir, id)
		if readErr != nil {
			unreadable++
			continue
		}
		all = append(all, place(task, statuses))
	}
	return all, unreadable, err
}

// strays is the tasks whose status is no column, and those statuses.
func strays(all []Task, columns []string) (listed []string, statuses map[string]bool) {
	statuses = map[string]bool{}
	for _, t := range all {
		if !slices.Contains(columns, t.Status) {
			listed = append(listed, fmt.Sprintf("%s (%s)", t.ID, t.Status))
			statuses[t.Status] = true
		}
	}
	return listed, statuses
}

// statusFilter keeps one column, everything (`all`), or by default what is not closed.
func statusFilter(statuses []repo.BoardStatus, wanted *string) func(Task) bool {
	return func(t Task) bool {
		switch {
		case wanted == nil:
			i := slices.IndexFunc(statuses, func(s repo.BoardStatus) bool { return s.Name == t.Status })
			return i < 0 || !statuses[i].Closed
		case *wanted == repo.AllStatuses:
			return true
		}
		return t.Status == *wanted
	}
}

// appFilter keeps the tasks about one app, under any of its names; all of them when app is nil.
func appFilter(x *index.Index, app *string) (func(Task) bool, error) {
	if app == nil {
		return func(Task) bool { return true }, nil
	}
	names, err := x.AppNames()
	if err != nil {
		return nil, err
	}
	about, err := requireApp(names, *app)
	if err != nil {
		return nil, err
	}
	return func(t Task) bool {
		return slices.ContainsFunc(t.Apps, func(name string) bool {
			slug, ok := names.Resolve(name)
			return ok && slug == about
		})
	}, nil
}

// sortByColumn orders by column, stray statuses after the last one, then by id.
func sortByColumn(tasks []Summary, columns []string) {
	position := func(status string) int {
		if i := slices.Index(columns, status); i >= 0 {
			return i
		}
		return len(columns)
	}
	slices.SortStableFunc(tasks, func(a, b Summary) int {
		return cmp.Or(cmp.Compare(position(a.Status), position(b.Status)), naturalCompare(a.ID, b.ID))
	})
}

func listNotes(unreadable int, stray []string) []string {
	notes := []string{}
	if unreadable > 0 {
		notes = append(notes, fmt.Sprintf("%d task files have errors; run %s check", unreadable, shared.CLIName))
	}
	if len(stray) > 0 {
		notes = append(notes, "not in any column, move them: "+strings.Join(stray, ", "))
	}
	return notes
}

// List shows the open tasks by default; status picks one column, or all of them.
func List(x *index.Index, status, app *string) (out ListAnswer, err error) {
	statuses, err := readStatuses(x.ContextDir)
	if err != nil {
		return out, err
	}
	isAbout, err := appFilter(x, app)
	if err != nil {
		return out, err
	}
	all, unreadable, err := readAll(x.ContextDir, statuses)
	if err != nil {
		return out, err
	}
	columns := statusNames(statuses)
	stray, strayStatuses := strays(all, columns)
	// A status that is no column is only accepted while a task still has it.
	if status != nil && *status != repo.AllStatuses && !strayStatuses[*status] {
		if _, err := statusAt(statuses, *status); err != nil {
			return out, err
		}
	}
	out = ListAnswer{columns, []Summary{}, listNotes(unreadable, stray)}
	inStatus := statusFilter(statuses, status)
	for _, t := range all {
		if inStatus(t) && isAbout(t) {
			out.Tasks = append(out.Tasks, Summary{t.ID, t.Title, t.Status, t.Apps})
		}
	}
	sortByColumn(out.Tasks, columns)
	return out, nil
}

func Show(x *index.Index, id string) (TaskAnswer, error) {
	task, _, err := requireTask(x.ContextDir, id)
	if err != nil {
		return TaskAnswer{}, err
	}
	statuses, err := readStatuses(x.ContextDir)
	if err != nil {
		return TaskAnswer{}, err
	}
	return TaskAnswer{place(task, statuses)}, nil
}

func Add(x *index.Index, title string, apps []string, body string) (out TaskAnswer, err error) {
	title = strings.TrimSpace(title)
	if title == "" {
		return out, errors.New("a task needs a title")
	}
	if body != "" {
		body += "\n"
	}
	dir := x.ContextDir
	err = x.Transaction(func() error {
		statuses, err := readStatuses(dir)
		if err != nil {
			return err
		}
		slugs, err := resolveApps(x, apps)
		if err != nil {
			return err
		}
		id, err := nextID(dir)
		if err != nil {
			return err
		}
		if err := os.MkdirAll(filepath.Join(dir, repo.TasksDir), 0o777); err != nil {
			return err
		}
		out.Task = Task{id, title, statuses[0].Name, slugs, body}
		fields := []repo.Field{{Key: "title", Value: title}, {Key: "status", Value: statuses[0].Name}, {Key: "apps", Value: slugs}}
		return writeTask(dir, id, fields, body)
	})
	return out, err
}

// resolveApps turns names into slugs, without repeats.
func resolveApps(x *index.Index, apps []string) ([]string, error) {
	names, err := x.AppNames()
	if err != nil {
		return nil, err
	}
	slugs := []string{}
	for _, name := range apps {
		slug, err := requireApp(names, name)
		if err != nil {
			return nil, err
		}
		if !slices.Contains(slugs, slug) {
			slugs = append(slugs, slug)
		}
	}
	return slugs, nil
}

// nextID is one above the highest `T-<n>`.
func nextID(dir string) (string, error) {
	ids, err := taskIDs(dir)
	highest := 0
	for _, id := range ids {
		if m := numberedID.FindStringSubmatch(id); m != nil {
			n, _ := strconv.Atoi(m[1])
			highest = max(highest, n)
		}
	}
	return fmt.Sprintf("T-%d", highest+1), err
}

// Move fails when the task is already there, so moving to a working column claims it.
func Move(x *index.Index, id, status, note string) (out TaskAnswer, err error) {
	dir := x.ContextDir
	err = x.Transaction(func() error {
		statuses, err := readStatuses(dir)
		if err != nil {
			return err
		}
		if _, err := statusAt(statuses, status); err != nil {
			return err
		}
		task, fields, err := requireTask(dir, id)
		if err != nil {
			return err
		}
		out.Task = place(task, statuses)
		if out.Task.Status == status {
			return fmt.Errorf("%s is already %s", id, status)
		}
		if note != "" {
			if task.Body != "" && !strings.HasSuffix(task.Body, "\n") {
				task.Body += "\n"
			}
			task.Body += "- " + note + "\n"
		}
		out.Task.Status, out.Task.Body = status, task.Body
		return writeTask(dir, id, setField(fields, "status", status), task.Body)
	})
	return out, err
}
