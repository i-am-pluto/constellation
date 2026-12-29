// Package board is the task board and the connection roles. Writes hold the context repo's lock,
// so two processes on one machine cannot claim the same task or take the same id.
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
	"time"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

var numberedID = regexp.MustCompile(`^T-(\d+)$`)

func taskFile(id string) string { return model.TasksDir + "/" + id + model.MarkdownExt }

func taskIDs(dir string) ([]string, error) {
	files, err := repo.ListContextMarkdown(dir, model.TasksDir)
	for i, f := range files {
		files[i] = strings.TrimSuffix(filepath.Base(f), model.MarkdownExt)
	}
	return files, err
}

func readTask(dir, id string) (model.Task, []model.Field, error) {
	text, err := repo.ReadStored(dir, taskFile(id))
	if err != nil {
		return model.Task{}, nil, err
	}
	return repo.ParseTask(taskFile(id), string(text))
}

// requireTask matches the id against the files there are, so it can never reach outside `tasks/`.
func requireTask(dir, id string) (model.Task, []model.Field, error) {
	ids, err := taskIDs(dir)
	if err != nil {
		return model.Task{}, nil, err
	}
	if !slices.Contains(ids, id) {
		return model.Task{}, nil, model.Errorf(model.CodeNotFound, "no task %q. Run: %s tasks", id, shared.CLIName)
	}
	task, fields, err := readTask(dir, id)
	if err != nil {
		err = model.Errorf(model.CodeInvalidFile, "%s: %v", taskFile(id), err)
	}
	return task, fields, err
}

func writeTask(dir, id string, fields []model.Field, body string) error {
	text, err := repo.RenderTask(fields, body)
	if err != nil {
		return err
	}
	return shared.WriteFileAtomically(filepath.Join(dir, taskFile(id)), text)
}

// write runs work as the only writer of the context repo, with the index held still.
func write(x *query.Index, work func() error) (err error) {
	unlock, err := repo.Lock(x.ContextDir)
	if err != nil {
		return err
	}
	defer func() { err = errors.Join(err, unlock()) }()
	return x.Transaction(work)
}

// withStatus sets the column. A task in the first one is free: nobody is working on it.
func withStatus(fields []model.Field, statuses []model.BoardStatus, status string) []model.Field {
	if status == statuses[0].Name {
		fields = dropClaim(fields)
	}
	return setField(fields, "status", status)
}

func dropClaim(fields []model.Field) []model.Field {
	return slices.DeleteFunc(fields, func(f model.Field) bool { return f.Key == "claimed_by" || f.Key == "claimed_at" })
}

func setField(fields []model.Field, key string, value any) []model.Field {
	for i := range fields {
		if fields[i].Key == key {
			fields[i].Value = value
			return fields
		}
	}
	return append(fields, model.Field{Key: key, Value: value})
}

func readStatuses(dir string) ([]model.BoardStatus, error) {
	ws, err := repo.ReadWorkspace(dir)
	if err != nil {
		return nil, err
	}
	return repo.BoardStatuses(ws), nil
}

func statusNames(statuses []model.BoardStatus) []string {
	names := make([]string, len(statuses))
	for i, s := range statuses {
		names[i] = s.Name
	}
	return names
}

func statusAt(statuses []model.BoardStatus, name string) (int, error) {
	i := slices.IndexFunc(statuses, func(s model.BoardStatus) bool { return s.Name == name })
	if i < 0 {
		missing := model.Errorf(model.CodeNotFound, "status must be one of %s", strings.Join(statusNames(statuses), ", "))
		missing.Suggestions = statusNames(statuses)
		return i, missing
	}
	return i, nil
}

func place(t model.Task, statuses []model.BoardStatus) model.BoardTask {
	out := model.BoardTask{ID: t.ID, Title: t.Title, Status: cmp.Or(t.Status, statuses[0].Name), Apps: t.Apps, Body: t.Body}
	if out.Status != statuses[0].Name {
		out.Claim = model.Claim{ClaimedBy: t.ClaimedBy, ClaimedAt: t.ClaimedAt}
	}
	return out
}

func requireApp(x *query.Index, names query.AppNames, name string) (string, error) {
	if slug, ok := names.Resolve(name); ok {
		return slug, nil
	}
	file, err := x.BrokenAppFile(name)
	if err != nil {
		return "", err
	}
	if file != "" {
		return "", model.Errorf(model.CodeInvalidFile, "%s cannot be used. Run: %s check", file, shared.CLIName)
	}
	missing := model.Errorf(model.CodeNotFound, "no app %q", name)
	if missing.Suggestions = names.Suggest(name); len(missing.Suggestions) > 0 {
		missing.Message += ". Did you mean: " + strings.Join(missing.Suggestions, ", ")
	}
	return "", missing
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
func readAll(dir string, statuses []model.BoardStatus) (all []model.BoardTask, unreadable int, err error) {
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
func strays(all []model.BoardTask, columns []string) (listed []string, statuses map[string]bool) {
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
func statusFilter(statuses []model.BoardStatus, wanted *string) func(model.BoardTask) bool {
	return func(t model.BoardTask) bool {
		switch {
		case wanted == nil:
			i := slices.IndexFunc(statuses, func(s model.BoardStatus) bool { return s.Name == t.Status })
			return i < 0 || !statuses[i].Closed
		case *wanted == model.AllStatuses:
			return true
		}
		return t.Status == *wanted
	}
}

// appFilter keeps the tasks about the app with this slug, under any of its names.
func appFilter(names query.AppNames, about string) func(model.BoardTask) bool {
	return func(t model.BoardTask) bool {
		return slices.ContainsFunc(t.Apps, func(name string) bool {
			slug, ok := names.Resolve(name)
			return ok && slug == about
		})
	}
}

// sortByColumn orders by column, stray statuses after the last one, then by id.
func sortByColumn(tasks []model.TaskSummary, columns []string) {
	position := func(status string) int {
		if i := slices.Index(columns, status); i >= 0 {
			return i
		}
		return len(columns)
	}
	slices.SortStableFunc(tasks, func(a, b model.TaskSummary) int {
		return cmp.Or(cmp.Compare(position(a.Status), position(b.Status)), naturalCompare(a.ID, b.ID))
	})
}

func listWarnings(unreadable int, stray []string) []string {
	var notes []string
	if unreadable > 0 {
		notes = append(notes, fmt.Sprintf("%d task files have errors; run %s check", unreadable, shared.CLIName))
	}
	if len(stray) > 0 {
		notes = append(notes, "not in any column, move them: "+strings.Join(stray, ", "))
	}
	return notes
}

// List shows the open tasks by default; status picks one column, or all of them.
// It answers with a *ListAnswer, or a *NotFound for an app nobody has heard of.
func List(x *query.Index, status, app *string) (any, error) {
	statuses, err := readStatuses(x.ContextDir)
	if err != nil {
		return nil, err
	}
	isAbout := func(model.BoardTask) bool { return true }
	if app != nil {
		names, err := x.AppNames()
		if err != nil {
			return nil, err
		}
		about, ok := names.Resolve(*app)
		if !ok {
			return x.NotFound(*app, names)
		}
		isAbout = appFilter(names, about)
	}
	all, unreadable, err := readAll(x.ContextDir, statuses)
	if err != nil {
		return nil, err
	}
	columns := statusNames(statuses)
	stray, strayStatuses := strays(all, columns)
	// A status that is no column is only accepted while a task still has it.
	if status != nil && *status != model.AllStatuses && !strayStatuses[*status] && !slices.Contains(columns, *status) {
		return nil, model.Errorf(model.CodeUsage, "status must be one of %s", strings.Join(columns, ", "))
	}
	out := &model.ListAnswer{Columns: columns, Tasks: []model.TaskSummary{}, Warnings: listWarnings(unreadable, stray)}
	inStatus := statusFilter(statuses, status)
	for _, t := range all {
		if inStatus(t) && isAbout(t) {
			out.Tasks = append(out.Tasks, model.TaskSummary{ID: t.ID, Title: t.Title, Status: t.Status, Apps: t.Apps, Claim: t.Claim})
		}
	}
	sortByColumn(out.Tasks, columns)
	return out, nil
}

// Show answers with a *TaskAnswer, or a *NotFound when there is no such task.
func Show(x *query.Index, id string) (any, error) {
	ids, err := taskIDs(x.ContextDir)
	if err != nil {
		return nil, err
	}
	if !slices.Contains(ids, id) {
		return &model.NotFound{Asked: id, Reason: model.ReasonUnknownTask}, nil
	}
	task, _, err := requireTask(x.ContextDir, id)
	if err != nil {
		return nil, err
	}
	statuses, err := readStatuses(x.ContextDir)
	if err != nil {
		return nil, err
	}
	return &model.TaskAnswer{Task: place(task, statuses)}, nil
}

func Add(x *query.Index, title string, apps []string, body string) (out model.TaskAnswer, err error) {
	title = strings.TrimSpace(title)
	if title == "" {
		return out, model.Errorf(model.CodeUsage, "a task needs a title")
	}
	if body != "" {
		body += "\n"
	}
	dir := x.ContextDir
	err = write(x, func() error {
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
		if err := os.MkdirAll(filepath.Join(dir, model.TasksDir), 0o777); err != nil {
			return err
		}
		out.Task = model.BoardTask{ID: id, Title: title, Status: statuses[0].Name, Apps: slugs, Body: body}
		fields := []model.Field{{Key: "title", Value: title}, {Key: "status", Value: statuses[0].Name}, {Key: "apps", Value: slugs}}
		return writeTask(dir, id, fields, body)
	})
	return out, err
}

// resolveApps turns names into slugs, without repeats.
func resolveApps(x *query.Index, apps []string) ([]string, error) {
	names, err := x.AppNames()
	if err != nil {
		return nil, err
	}
	slugs := []string{}
	for _, name := range apps {
		slug, err := requireApp(x, names, name)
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
// With from, it also fails when the task is not there.
func Move(x *query.Index, id, status, note string, from *string) (out model.TaskAnswer, err error) {
	dir := x.ContextDir
	err = write(x, func() error {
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
		if from != nil && out.Task.Status != *from {
			return model.Errorf(model.CodeConflict, "%s is %s, not %s", id, out.Task.Status, *from)
		}
		if out.Task.Status == status {
			return model.Errorf(model.CodeConflict, "%s is already %s", id, status)
		}
		if note != "" {
			if task.Body != "" && !strings.HasSuffix(task.Body, "\n") {
				task.Body += "\n"
			}
			task.Body += "- " + note + "\n"
		}
		// A claim in a task of the first column is left over: it must not come back with the move.
		if out.Task.Status == statuses[0].Name {
			fields = dropClaim(fields)
		}
		out.Task.Status, out.Task.Body = status, task.Body
		if status == statuses[0].Name {
			out.Task.Claim = model.Claim{}
		}
		return writeTask(dir, id, withStatus(fields, statuses, status), task.Body)
	})
	return out, err
}

// Claim takes a task from the first column into the second for `as`. Asking again changes nothing,
// so a claim whose answer was lost can be retried.
func Claim(x *query.Index, id, as string) (out model.TaskAnswer, err error) {
	as = strings.TrimSpace(as)
	if as == "" {
		return out, model.Errorf(model.CodeUsage, "task claim needs --as <name>")
	}
	dir := x.ContextDir
	err = write(x, func() error {
		statuses, err := readStatuses(dir)
		if err != nil {
			return err
		}
		task, fields, err := requireTask(dir, id)
		if err != nil {
			return err
		}
		out.Task = place(task, statuses)
		at := slices.IndexFunc(statuses, func(s model.BoardStatus) bool { return s.Name == out.Task.Status })
		closed := at >= 0 && statuses[at].Closed
		switch holder := out.Task.ClaimedBy; {
		case holder == as && !closed:
			return nil
		case holder != "" && holder != as:
			return model.Errorf(model.CodeConflict, "%s is claimed by %s", id, holder)
		case out.Task.Status != statuses[0].Name:
			return model.Errorf(model.CodeConflict, "%s is %s; only a task in %s can be claimed", id, out.Task.Status, statuses[0].Name)
		case len(statuses) < 2:
			return model.Errorf(model.CodeConflict, "claiming needs a second column; add one with %s status add", shared.CLIName)
		case statuses[1].Closed:
			return model.Errorf(model.CodeConflict, "claiming needs an open second column; %s is closed", statuses[1].Name)
		}
		out.Task.Status = statuses[1].Name
		out.Task.Claim = model.Claim{ClaimedBy: as, ClaimedAt: time.Now().UTC().Format(time.RFC3339)}
		fields = setField(setField(fields, "claimed_by", as), "claimed_at", out.Task.ClaimedAt)
		return writeTask(dir, id, setField(fields, "status", out.Task.Status), task.Body)
	})
	return out, err
}
