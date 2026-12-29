package board

import (
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// writeList replaces only one section of workspace.yml, keeping the rest of the file and its comments.
func writeList(dir, section string, items []any) error {
	text, err := repo.ReadStored(dir, model.WorkspaceFile)
	if err != nil {
		return err
	}
	out, err := repo.ReplaceSection(string(text), section, items)
	if err != nil {
		return err
	}
	return shared.WriteFileAtomically(filepath.Join(dir, model.WorkspaceFile), out)
}

// editBoard reads the columns, lets change edit them and writes them back, one writer at a time.
func editBoard(x *query.Index, change func([]model.BoardStatus) (model.StatusChange, error)) (out model.StatusChange, err error) {
	err = write(x, func() error {
		statuses, err := readStatuses(x.ContextDir)
		if err != nil {
			return err
		}
		if out, err = change(statuses); err != nil {
			return err
		}
		items := make([]any, len(out.Statuses))
		for i, s := range out.Statuses {
			items[i] = s.Name
			if s.Closed {
				items[i] = struct {
					Name   string `yaml:"name"`
					Closed bool   `yaml:"closed"`
				}{s.Name, true}
			}
		}
		return writeList(x.ContextDir, "statuses", items)
	})
	return out, err
}

// tasksIn is the ids of the tasks in a column; one without a status is in the first. Unreadable files are left alone.
func tasksIn(dir string, statuses []model.BoardStatus, column string) ([]string, error) {
	ids, err := taskIDs(dir)
	found := []string{}
	for _, id := range ids {
		if task, _, readErr := readTask(dir, id); readErr == nil && place(task, statuses).Status == column {
			found = append(found, id)
		}
	}
	return found, err
}

// setStatus moves tasks to a column; free says they come from the first one, where no claim holds.
func setStatus(dir string, ids []string, statuses []model.BoardStatus, status string, free bool) error {
	for _, id := range ids {
		task, fields, err := readTask(dir, id)
		if err != nil {
			return err
		}
		if free {
			fields = dropClaim(fields)
		}
		if err := writeTask(dir, id, withStatus(fields, statuses, status), task.Body); err != nil {
			return err
		}
	}
	return nil
}

func assertNewStatus(statuses []model.BoardStatus, name string) error {
	if err := repo.AssertStatusName(name, "status name"); err != nil {
		return model.Errorf(model.CodeUsage, "%v", err)
	}
	if slices.Contains(statusNames(statuses), name) {
		return model.Errorf(model.CodeConflict, "status %q already exists", name)
	}
	return nil
}

// insert puts a status before another, or at the end when before is nil.
func insert(statuses []model.BoardStatus, status model.BoardStatus, before *string) ([]model.BoardStatus, error) {
	at := len(statuses)
	if before != nil {
		var err error
		if at, err = statusAt(statuses, *before); err != nil {
			return nil, err
		}
	}
	return slices.Insert(slices.Clone(statuses), at, status), nil
}

func Statuses(x *query.Index) (model.StatusChange, error) {
	statuses, err := readStatuses(x.ContextDir)
	return model.StatusChange{Statuses: statuses}, err
}

func AddStatus(x *query.Index, name string, before *string, closed bool) (model.StatusChange, error) {
	return editBoard(x, func(statuses []model.BoardStatus) (model.StatusChange, error) {
		if err := assertNewStatus(statuses, name); err != nil {
			return model.StatusChange{}, err
		}
		out, err := insert(statuses, model.BoardStatus{Name: name, Closed: closed}, before)
		return model.StatusChange{Statuses: out}, err
	})
}

// EditStatus moves a column and/or changes whether it is closed; what is nil stays.
func EditStatus(x *query.Index, name string, before *string, closed *bool) (model.StatusChange, error) {
	return editBoard(x, func(statuses []model.BoardStatus) (model.StatusChange, error) {
		at, err := statusAt(statuses, name)
		if err != nil {
			return model.StatusChange{}, err
		}
		edited := statuses[at]
		if closed != nil {
			edited.Closed = *closed
		}
		if before == nil {
			statuses[at] = edited
			return model.StatusChange{Statuses: statuses}, nil
		}
		if *before == name {
			return model.StatusChange{}, model.Errorf(model.CodeUsage, "a status cannot go before itself")
		}
		out, err := insert(slices.Delete(statuses, at, at+1), edited, before)
		return model.StatusChange{Statuses: out}, err
	})
}

func RenameStatus(x *query.Index, from, to string) (model.StatusChange, error) {
	return editBoard(x, func(statuses []model.BoardStatus) (model.StatusChange, error) {
		at, err := statusAt(statuses, from)
		if err != nil {
			return model.StatusChange{}, err
		}
		if err := assertNewStatus(statuses, to); err != nil {
			return model.StatusChange{}, err
		}
		moved, err := tasksIn(x.ContextDir, statuses, from)
		if err != nil {
			return model.StatusChange{}, err
		}
		statuses[at].Name = to
		if err := setStatus(x.ContextDir, moved, statuses, to, at == 0); err != nil {
			return model.StatusChange{}, err
		}
		return model.StatusChange{Statuses: statuses, ChangedTasks: moved}, nil
	})
}

// RemoveStatus: a column that still has tasks needs `to`, the column they go to.
func RemoveStatus(x *query.Index, name string, to *string) (model.StatusChange, error) {
	return editBoard(x, func(statuses []model.BoardStatus) (model.StatusChange, error) {
		at, err := statusAt(statuses, name)
		if err != nil {
			return model.StatusChange{}, err
		}
		remaining := slices.Delete(slices.Clone(statuses), at, at+1)
		if len(remaining) == 0 {
			return model.StatusChange{}, model.Errorf(model.CodeConflict, "the board needs at least one status")
		}
		moved, err := tasksIn(x.ContextDir, statuses, name)
		if err != nil {
			return model.StatusChange{}, err
		}
		if to != nil {
			if _, err := statusAt(remaining, *to); err != nil {
				return model.StatusChange{}, err
			}
			if err := setStatus(x.ContextDir, moved, remaining, *to, at == 0); err != nil {
				return model.StatusChange{}, err
			}
		} else if len(moved) > 0 {
			verb := "is"
			if len(moved) > 1 {
				verb = "are"
			}
			return model.StatusChange{}, model.Errorf(model.CodeConflict, "%s %s in %s; add --to <status>", strings.Join(moved, ", "), verb, name)
		}
		return model.StatusChange{Statuses: remaining, ChangedTasks: moved}, nil
	})
}
