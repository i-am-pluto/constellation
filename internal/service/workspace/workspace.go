// Package workspace is the context repo as a whole: finding it, creating it, checking and listing it.
package workspace

import (
	"fmt"
	"os"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// Dir is the context repo to use: the given one, else the one this user or the current directory points at.
func Dir(explicit string) (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}
	dir := repo.ResolveContextDir(explicit, cwd)
	if dir == "" {
		return "", model.Errorf(model.CodeUnavailable, "No context repo. Run: %s init <dir>", shared.CLIName)
	}
	return dir, nil
}

// Init creates a context repo and points this user at it.
func Init(dir string, force bool) (string, error) { return repo.Init(dir, force) }

// Check reports unreadable, unusable and missing files.
func Check(dir string) ([]model.Problem, error) {
	if err := repo.RequireWorkspaceFile(dir); err != nil {
		return nil, err
	}
	ctx, err := repo.Load(dir)
	if err != nil {
		return nil, err
	}
	problems, err := repo.ItemProblems(dir, ctx)
	if err != nil {
		return nil, err
	}
	content, err := repo.ContentProblems(dir, ctx)
	if err != nil {
		return nil, err
	}
	problems = append(problems, content...)
	problems = append(problems, unfillable(dir, ctx.Apps)...)
	return append(ctx.Problems, problems...), nil
}

// Items lists every skill, agent or plugin the context repo stores.
func Items(dir, kind string) ([]model.ListedItem, error) {
	if err := repo.RequireWorkspaceFile(dir); err != nil {
		return nil, err
	}
	return repo.ListItems(dir, kind)
}

// unfillable reports the recorded commands whose `<level>` cannot be filled in, which `verify` and
// loops would otherwise only show one app at a time.
func unfillable(dir string, apps []model.LoadedApp) (problems []model.Problem) {
	expand := query.NewExpander(dir)
	for _, app := range apps {
		report := func(field, why string) {
			if why != "" {
				problems = append(problems, model.Problem{Code: "unfillable_command", File: app.File, Message: field + ": " + why})
			}
		}
		check := func(field string, where map[string][]string, commands []string) {
			for i, command := range commands {
				_, why := expand.Expand(app.Placement, where, command)
				report(fmt.Sprintf("%s.read_only_commands[%d]", field, i), why)
			}
		}
		for i, c := range app.Connections {
			check(fmt.Sprintf("connections[%d]", i), c.Where, c.ReadOnlyCommands)
		}
		for i, l := range app.Links {
			check(fmt.Sprintf("links[%d]", i), nil, l.ReadOnlyCommands)
		}
		if p := app.Placement; p != nil && p.Lookup != nil {
			for i, command := range p.Lookup.ReadOnlyCommands {
				report(fmt.Sprintf("placement.lookup.read_only_commands[%d]", i), query.LookupRefusal(command))
			}
		}
	}
	return problems
}
