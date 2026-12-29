package cli

import (
	"constellation/internal/graph"
	"constellation/internal/index"
	"constellation/internal/legacy"
	"constellation/internal/repo"
	"errors"
)

const defaultLegacyContainer = "constellation-db-1"

func upkeepCommands() []command {
	return []command{
		{name: "init", group: "Upkeep", synopsis: "<dir> [--force]", summary: "create a context repo and point this user at it",
			min: 1, max: 1, flags: []string{"force"}, run: initCommand},
		{name: "check", group: "Upkeep", summary: "report unreadable, unusable and missing files; exit 1 if any",
			flags: contextOnly, run: checkCommand},
		{name: "reindex", group: "Upkeep", summary: "rebuild the search index (questions already do when files change)",
			flags: contextOnly, run: func(_ []string, f flags) error { return answer(f, (*index.Index).Reindex) }},
		{name: "graph index", group: "Upkeep", synopsis: "[repo...]", summary: "index the code and store who calls whom; can take minutes",
			max: -1, flags: contextOnly, run: graphIndexCommand},
		{name: "graph status", group: "Upkeep", summary: "code graph binary, last index and link count",
			flags: contextOnly, run: graphStatusCommand},
		{name: "export-legacy", group: "Upkeep", synopsis: "--out <dir> [--container <name>] [--input <dump.json>] [--force]",
			summary: "write the previous app's graph as context files (container " + defaultLegacyContainer + ")",
			flags:   []string{"out", "container", "input", "force"}, run: exportLegacyCommand},
	}
}

func initCommand(args []string, f flags) error {
	dir, err := repo.Init(args[0], f.has("force"))
	if err != nil {
		return err
	}
	return printJSON(map[string]string{"context": dir})
}

func checkCommand(_ []string, f flags) error {
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	ctx, err := repo.Load(dir)
	if err != nil {
		return err
	}
	problems, err := repo.ItemProblems(dir, ctx)
	if err != nil {
		return err
	}
	problems = append(ctx.Problems, problems...)
	if err := printJSON(map[string]any{"problems": problems}); err != nil {
		return err
	}
	if len(problems) > 0 {
		return errReported
	}
	return nil
}

func graphIndexCommand(repos []string, f flags) error {
	var result graph.Result
	err := withFreshIndex(f, func(x *index.Index) error {
		run, err := graph.Connect(graph.DefaultTimeout)
		if err != nil {
			return err
		}
		result, err = graph.Index(x, run, repos)
		return err
	})
	if err != nil {
		return err
	}
	if err := printJSON(result); err != nil {
		return err
	}
	if len(result.Failed) > 0 {
		return errReported
	}
	return nil
}

type graphStatus struct {
	Version        *string `json:"version"`
	Error          string  `json:"error,omitempty"`
	GraphIndexedAt *string `json:"graph_indexed_at"`
	Links          int     `json:"links"`
}

func graphStatusCommand(_ []string, f flags) error {
	return answer(f, func(x *index.Index) (out graphStatus, err error) {
		// The pinned version when the binary can be run, else why it cannot.
		if _, probe := graph.Connect(graph.DefaultTimeout); probe != nil {
			out.Error = probe.Error()
		} else {
			version := graph.Version
			out.Version = &version
		}
		at, err := x.GraphIndexedAt()
		if err != nil {
			return out, err
		}
		if at != "" {
			out.GraphIndexedAt = &at
		}
		out.Links, err = x.CountGraphLinks()
		return out, err
	})
}

func exportLegacyCommand(_ []string, f flags) error {
	out := f.value("out")
	if out == "" {
		return errors.New("export-legacy needs --out <dir>")
	}
	container := defaultLegacyContainer
	if f.has("container") {
		container = f.value("container")
	}
	result, err := legacy.Run(out, f.value("input"), container, f.has("force"))
	if err != nil {
		return err
	}
	return printJSON(result)
}
