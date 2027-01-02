package routes

import (
	"strings"
	"time"

	"constellation/internal/model"
	"constellation/internal/service/learn"
)

func learnCommands() []Command {
	from := "[--from " + strings.Join(model.ScanSources, ",") + "]"
	return []Command{
		{Name: "learn repos", Group: "Setup",
			synopsis: from + " [--since <YYYY-MM-DD>]",
			Summary:  "repos where past agent sessions ran commands, without the commands; private, ask first",
			flags:    []string{"from", "since"}, Run: learnReposCommand},
		{Name: "learn scan", Group: "Setup",
			synopsis: from + " [--repo <path,…>] [--since <YYYY-MM-DD>] [--match <text>]",
			Summary:  "commands that past agent sessions and shell history ran, less those with a secret; private, ask first",
			flags:    []string{"from", "repo", "since", "match"}, Run: learnScanCommand},
	}
}

// scanRequest is what the flags narrow the histories to.
func scanRequest(f Flags) (model.ScanRequest, error) {
	req := model.ScanRequest{Match: f.value("match"), Since: f.value("since")}
	if f.Has("from") {
		for _, source := range strings.Split(f.value("from"), ",") {
			source, err := parseChoice(source, "--from", model.ScanSources)
			if err != nil {
				return req, err
			}
			req.Sources = append(req.Sources, source)
		}
	}
	if f.Has("repo") {
		req.Repos = strings.Split(f.value("repo"), ",")
	}
	if f.Has("since") {
		if _, err := time.Parse(time.DateOnly, req.Since); err != nil {
			return req, model.Errorf(model.CodeUsage, "--since must be a date as YYYY-MM-DD")
		}
	}
	return req, nil
}

func learnReposCommand(_ []string, f Flags) error {
	req, err := scanRequest(f)
	if err != nil {
		return err
	}
	answer, err := learn.Repos(req)
	if err != nil {
		return err
	}
	return printJSON(answer)
}

func learnScanCommand(_ []string, f Flags) error {
	req, err := scanRequest(f)
	if err != nil {
		return err
	}
	answer, err := learn.Scan(req)
	if err != nil {
		return err
	}
	return printJSON(answer)
}
