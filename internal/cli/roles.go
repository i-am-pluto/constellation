package cli

import (
	"constellation/internal/board"
	"constellation/internal/index"
	"constellation/internal/repo"
	"errors"
	"strings"
)

func roleCommands() []command {
	kinds := strings.Join(repo.Kinds, "|")
	return []command{
		{name: "roles", group: "Roles", summary: "what a connection can be for, what each lists, and the apps using it",
			flags: contextOnly, run: func(_ []string, f flags) error { return answer(f, board.Roles) }},
		{name: "role add", group: "Roles", synopsis: "<name> [--description <text>]", summary: "add a role",
			min: 1, max: 1, flags: []string{"context", "description"},
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.RoleChange, error) { return board.AddRole(x, a[0], f.value("description")) })
			}},
		{name: "role edit", group: "Roles", synopsis: "<name> --description <text>", summary: "describe a role",
			min: 1, max: 1, flags: []string{"context", "description"}, run: roleEditCommand},
		{name: "role rename", group: "Roles", synopsis: "<name> <new-name>", summary: "rename a role, in the app files too",
			min: 2, max: 2, flags: contextOnly,
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.RoleChange, error) { return board.RenameRole(x, a[0], a[1]) })
			}},
		{name: "role remove", group: "Roles", synopsis: "<name> [--to <role>]", summary: "remove a role; --to says what its connections become",
			min: 1, max: 1, flags: []string{"context", "to"},
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (board.RoleChange, error) { return board.RemoveRole(x, a[0], f.optional("to")) })
			}},
		{name: "role attach", group: "Roles", synopsis: "<role> <name> --do <job> --when <text> [--type " + kinds + "]",
			summary: `attach a skill (default), agent or plugin; "how" returns it for every connection of that role`,
			min:     2, max: 2, flags: []string{"context", "do", "when", "type"}, run: attachCommand},
		{name: "role detach", group: "Roles", synopsis: "<role> <name> [--do <job>] [--type " + kinds + "]",
			summary: "take an item off a role; its file stays", min: 2, max: 2, flags: []string{"context", "do", "type"},
			run: detachCommand},
	}
}

func roleEditCommand(args []string, f flags) error {
	if !f.has("description") {
		return errors.New("role edit needs --description <text>")
	}
	return answer(f, func(x *index.Index) (board.RoleChange, error) {
		return board.DescribeRole(x, args[0], f.value("description"))
	})
}

func parseKind(f flags) (string, error) {
	kind := "skill"
	if f.has("type") {
		kind = f.value("type")
	}
	return parseChoice(kind, "--type", repo.Kinds)
}

func attachCommand(args []string, f flags) error {
	if f.value("do") == "" || f.value("when") == "" {
		return errors.New("role attach needs --do <job> and --when <text>")
	}
	kind, err := parseKind(f)
	if err != nil {
		return err
	}
	return answer(f, func(x *index.Index) (board.RoleChange, error) {
		return board.Attach(x, args[0], kind, args[1], f.value("do"), f.value("when"))
	})
}

func detachCommand(args []string, f flags) error {
	kind, err := parseKind(f)
	if err != nil {
		return err
	}
	return answer(f, func(x *index.Index) (board.RoleChange, error) {
		return board.Detach(x, args[0], kind, args[1], f.optional("do"))
	})
}
