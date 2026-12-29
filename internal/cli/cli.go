// Package cli is the `cstl` command: it matches the command line to a command and prints its answer.
package cli

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"

	"constellation/internal/shared"
)

const helpHint = "Run: " + shared.CLIName + " help"

// printJSON prints one compact JSON value per command: an agent pays for every byte.
func printJSON(value any) error {
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetEscapeHTML(false)
	return encoder.Encode(value)
}

func (c command) signature() string {
	if c.synopsis == "" {
		return c.name
	}
	return c.name + " " + c.synopsis
}

func (c command) usage() string {
	return "usage: " + shared.CLIName + " " + c.signature() + "\n  " + c.summary
}

func helpText(commands []command) string {
	group := func(name string) string {
		var lines []string
		for _, c := range commands {
			if c.group == name {
				lines = append(lines, "  "+c.signature()+"\n      "+c.summary)
			}
		}
		return strings.Join(lines, "\n")
	}
	return shared.CLIName + `: which apps exist, who owns them and who calls whom.

usage: ` + shared.CLIName + ` <command> [--context <dir>]

Questions:
` + group("Questions") + `

<name> is an app name or alias. An unknown one answers {"found":false} with suggestions.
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
func findCommand(commands []command, words []string) (*command, []string) {
	for length := min(2, len(words)); length >= 1; length-- {
		name := strings.Join(words[:length], " ")
		if i := slices.IndexFunc(commands, func(c command) bool { return c.name == name }); i >= 0 {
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
	commands := commandList()
	// `help`, `help <command>` and `<command> --help`.
	switch {
	case len(words) == 0:
		return printHelp(commands, nil)
	case words[0] == "help":
		return printHelp(commands, words[1:])
	case f.has("help"):
		return printHelp(commands, words)
	}
	c, args := findCommand(commands, words)
	if c == nil {
		return unknownCommand(commands, words[0])
	}
	if err := c.validate(args, f); err != nil {
		return err
	}
	return c.run(args, f)
}

func printHelp(commands []command, words []string) error {
	if found, _ := findCommand(commands, words); found != nil {
		fmt.Println(found.usage())
	} else {
		fmt.Println(helpText(commands))
	}
	return nil
}

func unknownCommand(commands []command, word string) error {
	names := make([]string, len(commands))
	for i, c := range commands {
		names[i] = c.name
	}
	return fmt.Errorf("unknown command %q. Commands: %s. %s", word, strings.Join(names, ", "), helpHint)
}

func (c command) validate(args []string, f flags) error {
	for _, name := range f.order {
		if !slices.Contains(c.flags, name) {
			return fmt.Errorf("%s %s does not take --%s\n%s", shared.CLIName, c.name, name, c.usage())
		}
	}
	if len(args) < c.min || (c.max >= 0 && len(args) > c.max) {
		return fmt.Errorf("wrong number of arguments\n%s", c.usage())
	}
	return nil
}

// Main runs one command and returns the exit code.
func Main(argv []string) int {
	err := dispatch(argv)
	if err == nil {
		return 0
	}
	if !errors.Is(err, errReported) {
		fmt.Fprintln(os.Stderr, err)
	}
	return 1
}
