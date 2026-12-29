package routes

import (
	"constellation/internal/model"
	"constellation/internal/service/graph"
	"constellation/internal/service/query"
	"constellation/internal/service/workspace"
	"constellation/internal/shared"
)

func upkeepCommands() []Command {
	return []Command{
		{Name: "init", Group: "Setup", synopsis: "<dir> [--force]", Summary: "create a context repo and point this user at it",
			min: 1, max: 1, flags: []string{"force"}, Run: initCommand},
		{Name: "check", Group: "Setup", Summary: "report unreadable, unusable and missing files; exit 1 if any",
			flags: contextOnly, Run: checkCommand},
		{Name: "reindex", Group: "Setup", Summary: "rebuild the search index (questions already do when files change)",
			flags: contextOnly, Run: func(_ []string, f Flags) error { return answer(f, (*query.Index).Reindex) }},
		{Name: "graph index", Group: "Setup", synopsis: "[repo...]", Summary: "index the code and store who calls whom; can take minutes",
			max: -1, flags: contextOnly, Run: graphIndexCommand},
		{Name: "graph status", Group: "Setup", Summary: "code graph binary, last index and link count",
			flags: contextOnly, Run: graphStatusCommand},
		{Name: "version", Group: "Setup", Summary: "the release, and the schema of the answers and files", Run: versionCommand},
	}
}

func initCommand(args []string, f Flags) error {
	dir, err := workspace.Init(args[0], f.Has("force"))
	if err != nil {
		return err
	}
	return printJSON(struct {
		Context string   `json:"context"`
		Next    []string `json:"next"`
	}{dir, []string{
		shared.CLIName + " help files",
		shared.CLIName + " check",
		shared.CLIName + " graph index",
	}})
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

func versionCommand([]string, Flags) error {
	return printJSON(struct {
		Version string `json:"version"`
		Schema  int    `json:"schema"`
	}{model.Version, model.Schema})
}
