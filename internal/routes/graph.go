package routes

import (
	"os"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/graph"
	"constellation/internal/service/query"
)

func graphCommands() []Command {
	return []Command{
		{Name: "graph index", Group: "Setup", synopsis: "[repo...]", Summary: "index the code and store who calls whom; can take minutes",
			max: -1, flags: contextOnly, Run: graphIndexCommand},
		{Name: "graph status", Group: "Setup", Summary: "code graph binary, last index and link count",
			flags: contextOnly, Run: graphStatusCommand},
		{Name: "graph show", Group: "Look up", synopsis: "[app] [--format " + strings.Join(graphFormats, "|") + "] [--full]",
			Summary: "every app and who calls whom, one edge for each pair; with an app, it and its neighbours",
			max:     1, flags: []string{"context", "format", "full"}, Run: graphShowCommand},
	}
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

const formatMermaid = "mermaid"

// graphFormats is the first by default.
var graphFormats = []string{"json", formatMermaid}

func graphShowCommand(args []string, f Flags) error {
	format := graphFormats[0]
	if f.Has("format") {
		format = f.value("format")
	}
	format, err := parseChoice(format, "--format", graphFormats)
	if err != nil {
		return err
	}
	var out any
	err = withFreshIndex(f, func(x *query.Index) (err error) {
		if err := currentApps(x, args); err != nil {
			return err
		}
		app := ""
		if len(args) > 0 {
			app = args[0]
		}
		out, err = x.GraphView(app, f.Has("full"))
		return err
	})
	if err != nil {
		return err
	}
	// A diagram is printed as it is; Mermaid redacts it, which printJSON does for every other answer.
	if view, ok := out.(*model.GraphView); ok && format == formatMermaid {
		_, err = os.Stdout.WriteString(query.Mermaid(view))
		return err
	}
	return printJSON(out)
}
