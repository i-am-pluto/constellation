package routes

import (
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/board"
	"constellation/internal/service/query"
)

func roleCommands() []Command {
	kinds := strings.Join(model.Kinds, "|")
	return []Command{
		{Name: "roles", Group: "Roles", Summary: "what a connection can be for, what each lists, and the apps using it",
			flags: contextOnly, Run: func(_ []string, f Flags) error { return answer(f, board.Roles) }},
		{Name: "role add", Group: "Roles", synopsis: "<name> [--description <text>]", Summary: "add a role",
			min: 1, max: 1, flags: []string{"context", "description"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.RoleChange, error) { return board.AddRole(x, a[0], f.value("description")) })
			}},
		{Name: "role edit", Group: "Roles", synopsis: "<name> --description <text>", Summary: "describe a role",
			min: 1, max: 1, flags: []string{"context", "description"}, Run: roleEditCommand},
		{Name: "role rename", Group: "Roles", synopsis: "<name> <new-name>", Summary: "rename a role, in the app files too",
			min: 2, max: 2, flags: contextOnly,
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.RoleChange, error) { return board.RenameRole(x, a[0], a[1]) })
			}},
		{Name: "role remove", Group: "Roles", synopsis: "<name> [--to <role>]", Summary: "remove a role; --to says what its connections become",
			min: 1, max: 1, flags: []string{"context", "to"},
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.RoleChange, error) { return board.RemoveRole(x, a[0], f.optional("to")) })
			}},
		{Name: "role attach", Group: "Roles", synopsis: "<role> <name> --do <job> --when <text> [--type " + kinds + "]",
			Summary: `attach a skill (default), agent or plugin; "how" returns it for every connection of that role`,
			min:     2, max: 2, flags: []string{"context", "do", "when", "type"}, Run: attachCommand},
		{Name: "role detach", Group: "Roles", synopsis: "<role> <name> [--do <job>] [--type " + kinds + "]",
			Summary: "take an item off a role; its file stays", min: 2, max: 2, flags: []string{"context", "do", "type"},
			Run: detachCommand},
	}
}

func roleEditCommand(args []string, f Flags) error {
	if !f.Has("description") {
		return model.Errorf(model.CodeUsage, "role edit needs --description <text>")
	}
	return answer(f, func(x *query.Index) (model.RoleChange, error) {
		return board.DescribeRole(x, args[0], f.value("description"))
	})
}

func parseKind(f Flags) (string, error) {
	kind := "skill"
	if f.Has("type") {
		kind = f.value("type")
	}
	return parseChoice(kind, "--type", model.Kinds)
}

func attachCommand(args []string, f Flags) error {
	if f.value("do") == "" || f.value("when") == "" {
		return model.Errorf(model.CodeUsage, "role attach needs --do <job> and --when <text>")
	}
	kind, err := parseKind(f)
	if err != nil {
		return err
	}
	return answer(f, func(x *query.Index) (model.RoleChange, error) {
		return board.Attach(x, args[0], kind, args[1], f.value("do"), f.value("when"))
	})
}

func detachCommand(args []string, f Flags) error {
	kind, err := parseKind(f)
	if err != nil {
		return err
	}
	return answer(f, func(x *query.Index) (model.RoleChange, error) {
		return board.Detach(x, args[0], kind, args[1], f.optional("do"))
	})
}
