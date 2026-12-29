package cli

import (
	"constellation/internal/board"
	"constellation/internal/index"
	"constellation/internal/repo"
	"errors"
	"strings"
)

func taskCommands() []command {
	return []command{
		{name: "tasks", group: "Tasks", synopsis: "[--status <status>|" + repo.AllStatuses + "] [--app <name>]",
			summary: "the board: its columns and the open tasks, or one column", flags: []string{"context", "status", "app"},
			run: tasksCommand},
		{name: "task", group: "Tasks", synopsis: "<id>", summary: "one task with its description and notes",
			min: 1, max: 1, flags: contextOnly,
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.TaskAnswer, error) { return board.Show(x, a[0]) })
			}},
		{name: "task add", group: "Tasks", synopsis: "<title...> [--app <name>]... [--body <text>]",
			summary: "create a task in the first column", min: 1, max: -1, flags: []string{"context", "app", "body"},
			run: func(words []string, f flags) error {
				return answer(f, func(x *index.Index) (board.TaskAnswer, error) {
					return board.Add(x, strings.Join(words, " "), f.values["app"], f.value("body"))
				})
			}},
		{name: "task move", group: "Tasks", synopsis: "<id> <status> [--note <text>]",
			summary: "change status; also how you claim a task (fails if already there)", min: 2, max: 2,
			flags: []string{"context", "note"},
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.TaskAnswer, error) { return board.Move(x, a[0], a[1], f.value("note")) })
			}},
	}
}

func tasksCommand(_ []string, f flags) error {
	if len(f.values["app"]) > 1 {
		return errors.New("tasks takes one --app")
	}
	return answer(f, func(x *index.Index) (board.ListAnswer, error) {
		return board.List(x, f.optional("status"), f.optional("app"))
	})
}
