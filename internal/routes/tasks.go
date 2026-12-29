package routes

import (
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/board"
	"constellation/internal/service/query"
)

func taskCommands() []Command {
	return []Command{
		{Name: "tasks", Group: "Tasks", synopsis: "[--status <status>|" + model.AllStatuses + "] [--app <name>]",
			Summary: "the board: its columns and the open tasks, or one column", flags: []string{"context", "status", "app"},
			Run: tasksCommand},
		{Name: "task", Group: "Tasks", synopsis: "<id>", Summary: "one task with its description and notes",
			min: 1, max: 1, flags: contextOnly,
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (any, error) { return board.Show(x, a[0]) })
			}},
		{Name: "task add", Group: "Tasks", synopsis: "<title...> [--app <name>]... [--body <text>]",
			Summary: "create a task in the first column", min: 1, max: -1, flags: []string{"context", "app", "body"},
			Run: func(words []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.TaskAnswer, error) {
					if err := currentApps(x, f.Values["app"]); err != nil {
						return model.TaskAnswer{}, err
					}
					return board.Add(x, strings.Join(words, " "), f.Values["app"], f.value("body"))
				})
			}},
		{Name: "task claim", Group: "Tasks", synopsis: "<id> --as <name>",
			Summary: "take a task from the first column into the second; safe to retry", min: 1, max: 1,
			flags: []string{"context", "as"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.TaskAnswer, error) { return board.Claim(x, a[0], f.value("as")) })
			}},
		{Name: "task move", Group: "Tasks", synopsis: "<id> <status> [--from <status>] [--note <text>]",
			Summary: "change status; fails if already there, or if not in --from", min: 2, max: 2,
			flags: []string{"context", "note", "from"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.TaskAnswer, error) {
					return board.Move(x, a[0], a[1], f.value("note"), f.optional("from"))
				})
			}},
	}
}

func tasksCommand(_ []string, f Flags) error {
	if len(f.Values["app"]) > 1 {
		return model.Errorf(model.CodeUsage, "tasks takes one --app")
	}
	return answer(f, func(x *query.Index) (any, error) {
		if err := currentApps(x, f.Values["app"]); err != nil {
			return nil, err
		}
		return board.List(x, f.optional("status"), f.optional("app"))
	})
}
