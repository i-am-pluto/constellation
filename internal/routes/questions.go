package routes

import (
	"os"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
)

func questionCommands() []Command {
	return []Command{
		{Name: "here", Group: "Look up", Summary: "the app and repo of the current directory (null when unknown)",
			flags: contextOnly, Run: hereCommand},
		{Name: "apps", Group: "Look up", synopsis: "[--on level=value]",
			Summary: "every app with its description and owners; --on only those whose listed placement has such a target",
			flags:   []string{"context", "on"}, Run: appsCommand},
		{Name: "app", Group: "Look up", synopsis: "<name> [--full]",
			Summary: "one app: owners, docs, links, connections, facts; --full adds the text of its file",
			min:     1, max: 1, flags: []string{"context", "full"}, Run: appCommand},
		{Name: "links", Group: "Look up", synopsis: "<name> [--direction " + strings.Join(directions, "|") + "]",
			Summary: `"in" is what calls it, "out" is what it calls (default ` + defaultDirection + ")",
			min:     1, max: 1, flags: []string{"context", "direction"}, Run: linksCommand},
		{Name: "how", Group: "Look up", synopsis: "<app> <role|app>",
			Summary: "how the app reaches a role (logs, database, ...) or another app, and what to use for it",
			min:     2, max: 2, flags: contextOnly,
			Run: func(a []string, f Flags) error {
				return answer(f, func(x *query.Index) (any, error) {
					if err := currentApps(x, a); err != nil {
						return nil, err
					}
					return x.How(a[0], a[1])
				})
			}},
		{Name: "env", Group: "Look up", Summary: "how the team's deployments are laid out: levels, targets and where to ask",
			flags: contextOnly, Run: func(_ []string, f Flags) error { return answer(f, (*query.Index).Environment) }},
		{Name: "search", Group: "Look up", synopsis: "<words...>", Summary: "search apps, the environment, decisions, tasks, skills, agents and plugins",
			min: 1, max: -1, flags: contextOnly,
			Run: func(words []string, f Flags) error {
				return answer(f, func(x *query.Index) (model.SearchAnswer, error) { return x.Search(strings.Join(words, " ")) })
			}},
	}
}

func appsCommand(_ []string, f Flags) error {
	return answer(f, func(x *query.Index) (model.AppList, error) {
		if f.Has("on") {
			return x.AppsOn(f.value("on"))
		}
		return x.ListApps()
	})
}

// currentApps replaces each "." with the app of the current directory.
func currentApps(x *query.Index, args []string) error {
	cwd, err := os.Getwd()
	if err != nil {
		return err
	}
	for i, arg := range args {
		if args[i], err = x.AppAt(arg, cwd); err != nil {
			return err
		}
	}
	return nil
}

func appCommand(args []string, f Flags) error {
	return answer(f, func(x *query.Index) (any, error) {
		if err := currentApps(x, args); err != nil {
			return nil, err
		}
		out, err := x.GetApp(args[0])
		if found, ok := out.(*model.AppAnswer); ok && !f.Has("full") {
			found.App.HasBody = strings.TrimSpace(found.App.Body) != ""
			found.App.Body = ""
		}
		return out, err
	})
}

func hereCommand(_ []string, f Flags) error {
	return answer(f, func(x *query.Index) (model.Here, error) {
		cwd, err := os.Getwd()
		if err != nil {
			return model.Here{}, err
		}
		return x.Here(cwd)
	})
}

const defaultDirection = "both"

var directions = []string{"in", "out", "both"}

func linksCommand(args []string, f Flags) error {
	direction := defaultDirection
	if f.Has("direction") {
		direction = f.value("direction")
	}
	direction, err := parseChoice(direction, "--direction", directions)
	if err != nil {
		return err
	}
	return answer(f, func(x *query.Index) (any, error) {
		if err := currentApps(x, args); err != nil {
			return nil, err
		}
		return x.Links(args[0], direction)
	})
}
