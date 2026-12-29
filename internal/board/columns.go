package board

// Changing the board itself. Tasks in a renamed or removed column move with the change.

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/index"
	"constellation/internal/repo"
	"constellation/internal/shared"
)

type Change struct {
	Statuses []repo.BoardStatus `json:"statuses"`
	Moved    []string           `json:"moved,omitzero"`
}

// writeList replaces only one section of workspace.yml, keeping the rest of the file and its comments.
func writeList(dir, section string, items []any) error {
	file := filepath.Join(dir, repo.WorkspaceFile)
	text, err := os.ReadFile(file)
	if err != nil {
		return err
	}
	out, err := repo.ReplaceSection(string(text), section, items)
	if err != nil {
		return err
	}
	return shared.WriteFileAtomically(file, out)
}

// editBoard reads the columns, lets change edit them and writes them back, one writer at a time.
func editBoard(x *index.Index, change func([]repo.BoardStatus) (Change, error)) (out Change, err error) {
	err = x.Transaction(func() error {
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
func tasksIn(dir string, statuses []repo.BoardStatus, column string) ([]string, error) {
	ids, err := taskIDs(dir)
	found := []string{}
	for _, id := range ids {
		if task, _, readErr := readTask(dir, id); readErr == nil && place(task, statuses).Status == column {
			found = append(found, id)
		}
	}
	return found, err
}

func setStatus(dir string, ids []string, status string) error {
	for _, id := range ids {
		task, fields, err := readTask(dir, id)
		if err != nil {
			return err
		}
		if err := writeTask(dir, id, setField(fields, "status", status), task.Body); err != nil {
			return err
		}
	}
	return nil
}

func assertNewStatus(statuses []repo.BoardStatus, name string) error {
	if err := repo.AssertStatusName(name, "status name"); err != nil {
		return err
	}
	if slices.Contains(statusNames(statuses), name) {
		return fmt.Errorf("status %q already exists", name)
	}
	return nil
}

// insert puts a status before another, or at the end when before is nil.
func insert(statuses []repo.BoardStatus, status repo.BoardStatus, before *string) ([]repo.BoardStatus, error) {
	at := len(statuses)
	if before != nil {
		var err error
		if at, err = statusAt(statuses, *before); err != nil {
			return nil, err
		}
	}
	return slices.Insert(slices.Clone(statuses), at, status), nil
}

func Statuses(x *index.Index) (Change, error) {
	statuses, err := readStatuses(x.ContextDir)
	return Change{Statuses: statuses}, err
}

func AddStatus(x *index.Index, name string, before *string, closed bool) (Change, error) {
	return editBoard(x, func(statuses []repo.BoardStatus) (Change, error) {
		if err := assertNewStatus(statuses, name); err != nil {
			return Change{}, err
		}
		out, err := insert(statuses, repo.BoardStatus{Name: name, Closed: closed}, before)
		return Change{Statuses: out}, err
	})
}

// EditStatus moves a column and/or changes whether it is closed; what is nil stays.
func EditStatus(x *index.Index, name string, before *string, closed *bool) (Change, error) {
	return editBoard(x, func(statuses []repo.BoardStatus) (Change, error) {
		at, err := statusAt(statuses, name)
		if err != nil {
			return Change{}, err
		}
		edited := statuses[at]
		if closed != nil {
			edited.Closed = *closed
		}
		if before == nil {
			statuses[at] = edited
			return Change{Statuses: statuses}, nil
		}
		if *before == name {
			return Change{}, errors.New("a status cannot go before itself")
		}
		out, err := insert(slices.Delete(statuses, at, at+1), edited, before)
		return Change{Statuses: out}, err
	})
}

func RenameStatus(x *index.Index, from, to string) (Change, error) {
	return editBoard(x, func(statuses []repo.BoardStatus) (Change, error) {
		at, err := statusAt(statuses, from)
		if err != nil {
			return Change{}, err
		}
		if err := assertNewStatus(statuses, to); err != nil {
			return Change{}, err
		}
		moved, err := tasksIn(x.ContextDir, statuses, from)
		if err != nil {
			return Change{}, err
		}
		if err := setStatus(x.ContextDir, moved, to); err != nil {
			return Change{}, err
		}
		statuses[at].Name = to
		return Change{statuses, moved}, nil
	})
}

// RemoveStatus: a column that still has tasks needs `to`, the column they go to.
func RemoveStatus(x *index.Index, name string, to *string) (Change, error) {
	return editBoard(x, func(statuses []repo.BoardStatus) (Change, error) {
		at, err := statusAt(statuses, name)
		if err != nil {
			return Change{}, err
		}
		remaining := slices.Delete(slices.Clone(statuses), at, at+1)
		if len(remaining) == 0 {
			return Change{}, errors.New("the board needs at least one status")
		}
		moved, err := tasksIn(x.ContextDir, statuses, name)
		if err != nil {
			return Change{}, err
		}
		if to != nil {
			if _, err := statusAt(remaining, *to); err != nil {
				return Change{}, err
			}
			if err := setStatus(x.ContextDir, moved, *to); err != nil {
				return Change{}, err
			}
		} else if len(moved) > 0 {
			verb := "is"
			if len(moved) > 1 {
				verb = "are"
			}
			return Change{}, fmt.Errorf("%s %s in %s; add --to <status>", strings.Join(moved, ", "), verb, name)
		}
		return Change{remaining, moved}, nil
	})
}
