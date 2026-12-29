package cli

import (
	"constellation/internal/install"
	"constellation/internal/repo"
	"strings"
)

func itemCommands() []command {
	var commands []command
	for _, kind := range repo.Kinds {
		commands = append(commands, listCommand(kind))
	}
	kinds := strings.Join(repo.Kinds, "|")
	return append(commands, command{
		name: "install", group: "Items",
		synopsis: "<" + kinds + "> <name> [--for " + strings.Join(repo.Harnesses, "|") + "] [--dry-run] [--force]",
		summary:  "put one into a harness for this user (default " + repo.Harnesses[0] + "); --force replaces a different one",
		min:      2, max: 2, flags: []string{"context", "for", "dry-run", "force"}, run: installCommand,
	})
}

func listCommand(kind string) command {
	return command{
		name: kind + "s", group: "Items", summary: "every " + kind + " the context repo stores", flags: []string{"context"},
		run: func(_ []string, f flags) error {
			dir, err := requireContextDir(f)
			if err != nil {
				return err
			}
			items, err := repo.ListItems(dir, kind)
			if err != nil {
				return err
			}
			return printJSON(map[string]any{kind + "s": items})
		},
	}
}

func installCommand(args []string, f flags) error {
	kind, err := parseChoice(args[0], "the type", repo.Kinds)
	if err != nil {
		return err
	}
	harness := repo.Harnesses[0]
	if f.has("for") {
		harness = f.value("for")
	}
	if harness, err = parseChoice(harness, "--for", repo.Harnesses); err != nil {
		return err
	}
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	result, err := install.Install(install.Request{
		ContextDir: dir, Kind: kind, Name: args[1], Harness: harness, DryRun: f.has("dry-run"), Force: f.has("force"),
	})
	if err != nil {
		return err
	}
	return printJSON(result)
}
