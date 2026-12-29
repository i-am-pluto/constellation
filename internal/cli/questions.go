package cli

import (
	"constellation/internal/index"
	"os"
	"strings"
)

func questionCommands() []command {
	return []command{
		{name: "here", group: "Questions", summary: "the app and repo of the current directory (null when unknown)",
			flags: contextOnly, run: hereCommand},
		{name: "apps", group: "Questions", summary: "every app with its description and owners", flags: contextOnly,
			run: func(_ []string, f flags) error { return answer(f, (*index.Index).ListApps) }},
		{name: "app", group: "Questions", synopsis: "<name>", summary: "one app: owners, docs, links, connections, facts",
			min: 1, max: 1, flags: contextOnly,
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (any, error) { return x.GetApp(a[0]) })
			}},
		{name: "links", group: "Questions", synopsis: "<name> [--direction " + strings.Join(directions, "|") + "]",
			summary: `"in" is what calls it, "out" is what it calls (default ` + defaultDirection + ")",
			min:     1, max: 1, flags: []string{"context", "direction"}, run: linksCommand},
		{name: "how", group: "Questions", synopsis: "<app> <role|app>",
			summary: "how the app reaches a role (logs, database, ...) or another app, and what to use for it",
			min:     2, max: 2, flags: contextOnly,
			run: func(a []string, f flags) error {
				return answer(f, func(x *index.Index) (any, error) { return x.How(a[0], a[1]) })
			}},
		{name: "search", group: "Questions", synopsis: "<words...>", summary: "search apps, decisions and tasks",
			min: 1, max: -1, flags: contextOnly,
			run: func(words []string, f flags) error {
				return answer(f, func(x *index.Index) (index.SearchAnswer, error) { return x.Search(strings.Join(words, " ")) })
			}},
	}
}

func hereCommand(_ []string, f flags) error {
	return answer(f, func(x *index.Index) (index.Here, error) {
		cwd, err := os.Getwd()
		if err != nil {
			return index.Here{}, err
		}
		return x.Here(cwd)
	})
}

const defaultDirection = "both"

var directions = []string{"in", "out", "both"}

func linksCommand(args []string, f flags) error {
	direction := defaultDirection
	if f.has("direction") {
		direction = f.value("direction")
	}
	direction, err := parseChoice(direction, "--direction", directions)
	if err != nil {
		return err
	}
	return answer(f, func(x *index.Index) (any, error) { return x.Links(args[0], direction) })
}
