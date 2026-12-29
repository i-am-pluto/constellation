package cli

import (
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"

	"constellation/internal/routes"
	"constellation/internal/shared"
)

const helpHint = "Run: " + shared.CLIName + " help"

func helpText(commands []routes.Command) string {
	group := func(name string) string {
		var lines []string
		for _, c := range commands {
			if c.Group == name {
				lines = append(lines, "  "+c.Signature()+"\n      "+c.Summary)
			}
		}
		return strings.Join(lines, "\n")
	}
	return shared.CLIName + `: which apps exist, who owns them and who calls whom.

usage: ` + shared.CLIName + ` <command> [--context <dir>]

Questions:
` + group("Questions") + `

<name> is an app name or alias, or "." for the app of the current directory. An unknown one answers {"found":false} with suggestions.
"reason" says why nothing was found. "role_not_recorded" means nobody wrote it down: look in "app_dir", then add
it to "record_in".
"coverage" says whether links found in code are all there: "graph" is never, stale or fresh.
"notes" in an answer says what it may be missing. "repos" gives the directory of each repo cited in "evidence".

Tasks:
` + group("Tasks") + `

Roles of connections (an app's logs, database, ...):
` + group("Roles") + `

Skills, agents and plugins:
` + group("Items") + `

Upkeep:
` + group("Upkeep") + `

Every command prints one JSON value on stdout. Errors are text on stderr with exit code 1.`
}

// findCommand matches subcommands first; nil when the first words name no command.
func findCommand(commands []routes.Command, words []string) (*routes.Command, []string) {
	for length := min(2, len(words)); length >= 1; length-- {
		name := strings.Join(words[:length], " ")
		if i := slices.IndexFunc(commands, func(c routes.Command) bool { return c.Name == name }); i >= 0 {
			return &commands[i], words[length:]
		}
	}
	return nil, nil
}

func dispatch(argv []string) error {
	words, f, err := parseCommandLine(argv)
	if err != nil {
		return err
	}
	commands := routes.CommandList()
	// `help`, `help <command>` and `<command> --help`.
	switch {
	case len(words) == 0:
		return printHelp(commands, nil)
	case words[0] == "help":
		return printHelp(commands, words[1:])
	case f.Has("help"):
		return printHelp(commands, words)
	}
	c, args := findCommand(commands, words)
	if c == nil {
		return unknownCommand(commands, words[0])
	}
	// A permission rule matches how the line starts, such as `cstl install`, so nothing may come before the command.
	if name := strings.Fields(c.Name); !slices.Equal(argv[:len(name)], name) {
		return fmt.Errorf("the command comes first, before any option or \"--\"\n%s", c.Usage())
	}
	if err := c.Validate(args, f); err != nil {
		return err
	}
	return c.Run(args, f)
}

func printHelp(commands []routes.Command, words []string) error {
	if found, _ := findCommand(commands, words); found != nil {
		fmt.Println(found.Usage())
	} else {
		fmt.Println(helpText(commands))
	}
	return nil
}

func unknownCommand(commands []routes.Command, word string) error {
	names := make([]string, len(commands))
	for i, c := range commands {
		names[i] = c.Name
	}
	return fmt.Errorf("unknown command %q. Commands: %s. %s", word, strings.Join(names, ", "), helpHint)
}

// Main runs one command and returns the exit code.
func Main(argv []string) int {
	err := dispatch(argv)
	if err == nil {
		return 0
	}
	if !errors.Is(err, routes.ErrReported) {
		fmt.Fprintln(os.Stderr, shared.Redact(err.Error()))
	}
	return 1
}
