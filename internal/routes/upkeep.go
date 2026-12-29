package routes

import (
	"errors"

	"constellation/internal/model"
	"constellation/internal/service/graph"
	"constellation/internal/service/legacy"
	"constellation/internal/service/query"
	"constellation/internal/service/workspace"
)

const defaultLegacyContainer = "constellation-db-1"

func upkeepCommands() []Command {
	return []Command{
		{Name: "init", Group: "Upkeep", synopsis: "<dir> [--force]", Summary: "create a context repo and point this user at it",
			min: 1, max: 1, flags: []string{"force"}, Run: initCommand},
		{Name: "check", Group: "Upkeep", Summary: "report unreadable, unusable and missing files; exit 1 if any",
			flags: contextOnly, Run: checkCommand},
		{Name: "reindex", Group: "Upkeep", Summary: "rebuild the search index (questions already do when files change)",
			flags: contextOnly, Run: func(_ []string, f Flags) error { return answer(f, (*query.Index).Reindex) }},
		{Name: "graph index", Group: "Upkeep", synopsis: "[repo...]", Summary: "index the code and store who calls whom; can take minutes",
			max: -1, flags: contextOnly, Run: graphIndexCommand},
		{Name: "graph status", Group: "Upkeep", Summary: "code graph binary, last index and link count",
			flags: contextOnly, Run: graphStatusCommand},
		{Name: "export-legacy", Group: "Upkeep", synopsis: "--out <dir> [--container <name>] [--input <dump.json>] [--force]",
			Summary: "write the previous app's graph as context files (container " + defaultLegacyContainer + ")",
			flags:   []string{"out", "container", "input", "force"}, Run: exportLegacyCommand},
	}
}

func initCommand(args []string, f Flags) error {
	dir, err := workspace.Init(args[0], f.Has("force"))
	if err != nil {
		return err
	}
	return printJSON(map[string]string{"context": dir})
}

func checkCommand(_ []string, f Flags) error {
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	problems, err := workspace.Check(dir)
	if err != nil {
		return err
	}
	if err := printJSON(map[string]any{"context": dir, "problems": problems}); err != nil {
		return err
	}
	if len(problems) > 0 {
		return ErrReported
	}
	return nil
}

func graphIndexCommand(repos []string, f Flags) error {
	var result model.GraphResult
	err := withFreshIndex(f, func(x *query.Index) (err error) {
		result, err = graph.IndexRepos(x, repos)
		return err
	})
	if err != nil {
		return err
	}
	if err := printJSON(result); err != nil {
		return err
	}
	if len(result.Failed) > 0 {
		return ErrReported
	}
	return nil
}

func graphStatusCommand(_ []string, f Flags) error { return answer(f, graph.Status) }

func exportLegacyCommand(_ []string, f Flags) error {
	out := f.value("out")
	if out == "" {
		return errors.New("export-legacy needs --out <dir>")
	}
	container := defaultLegacyContainer
	if f.Has("container") {
		container = f.value("container")
	}
	result, err := legacy.Run(out, f.value("input"), container, f.Has("force"))
	if err != nil {
		return err
	}
	return printJSON(result)
}
