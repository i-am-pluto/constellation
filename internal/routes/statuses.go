package routes

import (
	"constellation/internal/model"
	"constellation/internal/service/board"
	"constellation/internal/service/query"
)

// statusCommands change the board; help lists them with the tasks.
func statusCommands() []Command {
	return []Command{
		{Name: "statuses", Group: "Tasks", Summary: "the columns of the board, in order", flags: contextOnly,
			Run: func(_ []string, f Flags) error { return answer(f, board.Statuses) }},
		{Name: "status add", Group: "Status", synopsis: "<name> [--before <status>] [--closed]",
			Summary: `add a column; a closed one is left out of "tasks"`, min: 1, max: 1,
			flags: []string{"context", "before", "closed"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.StatusChange, error) {
					return board.AddStatus(x, a[0], f.optional("before"), f.Has("closed"))
				})
			}},
		{Name: "status edit", Group: "Status", synopsis: "<name> [--before <status>] [--closed|--open]",
			Summary: "reorder, close or reopen a column", min: 1, max: 1, flags: []string{"context", "before", "closed", "open"},
			Run: statusEditCommand},
		{Name: "status rename", Group: "Status", synopsis: "<name> <new-name>", Summary: "rename a column and move its tasks along",
			min: 2, max: 2, flags: contextOnly,
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.StatusChange, error) { return board.RenameStatus(x, a[0], a[1]) })
			}},
		{Name: "status remove", Group: "Status", synopsis: "<name> [--to <status>]", Summary: "remove a column; --to says where its tasks go",
			min: 1, max: 1, flags: []string{"context", "to"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.StatusChange, error) { return board.RemoveStatus(x, a[0], f.optional("to")) })
			}},
	}
}

func statusEditCommand(args []string, f Flags) error {
	if f.Has("closed") && f.Has("open") {
		return model.Errorf(model.CodeUsage, "--closed and --open exclude each other")
	}
	var closed *bool
	if f.Has("closed") || f.Has("open") {
		value := f.Has("closed")
		closed = &value
	}
	if closed == nil && !f.Has("before") {
		return model.Errorf(model.CodeUsage, "status edit needs --before, --closed or --open")
	}
	return answer(f, func(x *query.Index) (model.StatusChange, error) {
		return board.EditStatus(x, args[0], f.optional("before"), closed)
	})
}
