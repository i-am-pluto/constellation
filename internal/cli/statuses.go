package cli

import (
	"constellation/internal/board"
	"constellation/internal/index"
	"errors"
)

// statusCommands change the board; help lists them with the tasks.
func statusCommands() []command {
	return []command{
		{name: "statuses", group: "Tasks", summary: "the columns of the board, in order", flags: contextOnly,
			run: func(_ []string, f flags) error { return answer(f, board.Statuses) }},
		{name: "status add", group: "Tasks", synopsis: "<name> [--before <status>] [--closed]",
			summary: `add a column; a closed one is left out of "tasks"`, min: 1, max: 1,
			flags: []string{"context", "before", "closed"},
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.Change, error) {
					return board.AddStatus(x, a[0], f.optional("before"), f.has("closed"))
				})
			}},
		{name: "status edit", group: "Tasks", synopsis: "<name> [--before <status>] [--closed|--open]",
			summary: "reorder, close or reopen a column", min: 1, max: 1, flags: []string{"context", "before", "closed", "open"},
			run: statusEditCommand},
		{name: "status rename", group: "Tasks", synopsis: "<name> <new-name>", summary: "rename a column and move its tasks along",
			min: 2, max: 2, flags: contextOnly,
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.Change, error) { return board.RenameStatus(x, a[0], a[1]) })
			}},
		{name: "status remove", group: "Tasks", synopsis: "<name> [--to <status>]", summary: "remove a column; --to says where its tasks go",
			min: 1, max: 1, flags: []string{"context", "to"},
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.Change, error) { return board.RemoveStatus(x, a[0], f.optional("to")) })
			}},
	}
}

func statusEditCommand(args []string, f flags) error {
	if f.has("closed") && f.has("open") {
		return errors.New("--closed and --open exclude each other")
	}
	var closed *bool
	if f.has("closed") || f.has("open") {
		value := f.has("closed")
		closed = &value
	}
	if closed == nil && !f.has("before") {
		return errors.New("status edit needs --before, --closed or --open")
	}
	return answer(f, func(x *index.Index) (board.Change, error) {
		return board.EditStatus(x, args[0], f.optional("before"), closed)
	})
}
