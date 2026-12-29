package routes

import (
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/install"
	"constellation/internal/service/workspace"
)

func itemCommands() []Command {
	var commands []Command
	for _, kind := range model.Kinds {
		commands = append(commands, listCommand(kind))
	}
	kinds := strings.Join(model.Kinds, "|")
	return append(commands, Command{
		Name: "install", Group: "Skills, agents and plugins",
		synopsis: "<" + kinds + "> <name> [--for " + strings.Join(model.Harnesses, "|") + "] [--dry-run] [--force]",
		Summary:  "put one into a harness for this user (default " + model.Harnesses[0] + "); --force replaces a different one",
		min:      2, max: 2, flags: []string{"context", "for", "dry-run", "force"}, Run: installCommand,
	})
}

func listCommand(kind string) Command {
	return Command{
		Name: kind + "s", Group: "Skills, agents and plugins", Summary: "every " + kind + " the context repo stores", flags: []string{"context"},
		Run: func(_ []string, f Flags) error {
			dir, err := requireContextDir(f)
			if err != nil {
				return err
			}
			items, err := workspace.Items(dir, kind)
			if err != nil {
				return err
			}
			return printJSON(map[string]any{kind + "s": items})
		},
	}
}

func installCommand(args []string, f Flags) error {
	kind, err := parseChoice(args[0], "the type", model.Kinds)
	if err != nil {
		return err
	}
	harness := model.Harnesses[0]
	if f.Has("for") {
		harness = f.value("for")
	}
	if harness, err = parseChoice(harness, "--for", model.Harnesses); err != nil {
		return err
	}
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	result, err := install.Install(model.InstallRequest{
		ContextDir: dir, Kind: kind, Name: args[1], Harness: harness, DryRun: f.Has("dry-run"), Force: f.Has("force"),
	})
	if err != nil {
		return err
	}
	return printJSON(result)
}
