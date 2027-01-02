package routes

import (
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/learn"
)

func learnCommands() []Command {
	return []Command{
		{Name: "learn scan", Group: "Setup",
			synopsis: "[--from " + strings.Join(model.ScanSources, ",") + "] [--match <text>]",
			Summary:  "commands that past agent sessions and shell history ran, less those with a secret; private, ask first",
			flags:    []string{"from", "match"}, Run: learnScanCommand},
	}
}

func learnScanCommand(_ []string, f Flags) error {
	req := model.ScanRequest{Match: f.value("match")}
	if f.Has("from") {
		for _, source := range strings.Split(f.value("from"), ",") {
			source, err := parseChoice(source, "--from", model.ScanSources)
			if err != nil {
				return err
			}
			req.Sources = append(req.Sources, source)
		}
	}
	answer, err := learn.Scan(req)
	if err != nil {
		return err
	}
	return printJSON(answer)
}
