// Package loop runs prompts against an app again and again: what a run may do, when cron starts it
// and where its reports go.
package loop

import (
	"os"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

var (
	// healthRoles are reported as blind when no command can read them.
	healthRoles = []string{"logs", "metrics", "alerts", "runtime", "comms", "cost"}
	// dependencyRoles are read for the apps this one calls.
	dependencyRoles = []string{"runtime", "alerts"}
)

const (
	windowMark   = "<window>"
	previousMark = "{{previous}}"
)

// refusal says why a recorded command cannot be allowed, "" when it can. A rule matches the command
// text, so anything a shell or the rule would read as more than this one command is refused.
func refusal(command string) string {
	switch {
	case strings.HasPrefix(command, "GET "):
		return "is a request, not a command; record it as a curl command"
	case strings.Contains(command, "<") && strings.Contains(command, ">"):
		return "has a placeholder to fill in"
	case strings.Contains(command, `\"`) || strings.Contains(command, `\'`):
		return "escapes a quote"
	}
	var quote rune
	for _, r := range command {
		switch {
		case r == '\n' || r == '`' || r == '*':
			return "holds a line break, backquote or *"
		case quote != 0:
			if r == quote {
				quote = 0
			}
		case r == '\'' || r == '"':
			quote = r
		case strings.ContainsRune(";&|<>", r):
			return "is more than one command"
		}
	}
	switch {
	case strings.Contains(command, "$("):
		return "runs another command"
	case shared.CommandHoldsSecret(command):
		return "holds a secret; refer to it as $NAME"
	}
	return ""
}

func appView(x *query.Index, name string) (model.AppView, error) {
	answer, err := x.GetApp(name)
	if err != nil {
		return model.AppView{}, err
	}
	found, ok := answer.(*model.AppAnswer)
	if !ok {
		return model.AppView{}, model.Errorf(model.CodeNotFound, "no app %q. Run: %s apps", name, shared.CLIName)
	}
	return found.App, nil
}

// resolveApp is the app's own name for what was typed, "." being the current directory's.
func resolveApp(x *query.Index, asked string) (model.AppView, error) {
	directory, err := os.Getwd()
	if err != nil {
		return model.AppView{}, err
	}
	name, err := x.AppAt(asked, directory)
	if err != nil {
		return model.AppView{}, err
	}
	return appView(x, name)
}

// commandsOf is the recorded commands of the app, what it links to and what its dependencies show.
func commandsOf(x *query.Index, app model.AppView) ([]string, error) {
	var commands []string
	for _, m := range slices.Concat(app.Connections, app.Links) {
		commands = append(commands, m.ReadOnlyCommands...)
	}
	for _, link := range app.Links {
		dependency, err := appView(x, link.To)
		// A link may point at something that is not an app.
		if failure, ok := err.(*model.Error); ok && failure.Code == model.CodeNotFound {
			continue
		}
		if err != nil {
			return nil, err
		}
		for _, c := range dependency.Connections {
			if slices.Contains(dependencyRoles, c.Role) {
				commands = append(commands, c.ReadOnlyCommands...)
			}
		}
	}
	return commands, nil
}

// Plan is the prompt and the commands of a loop for an app, as they would be now.
func Plan(x *query.Index, loop model.Loop, app model.AppView, window string) (model.LoopPlan, error) {
	var plan model.LoopPlan
	commands, err := commandsOf(x, app)
	if err != nil {
		return plan, err
	}
	for _, command := range commands {
		command = strings.TrimSpace(strings.ReplaceAll(command, windowMark, window))
		why := refusal(command)
		switch {
		case why != "":
			skipped := model.SkippedCommand{Command: shared.RedactCommand(command), Why: why}
			if !slices.Contains(plan.Skipped, skipped) {
				plan.Skipped = append(plan.Skipped, skipped)
			}
		case command != "" && !slices.Contains(plan.Allow, command):
			plan.Allow = append(plan.Allow, command)
		}
	}
	for _, role := range healthRoles {
		readable := slices.ContainsFunc(app.Connections, func(c model.Match) bool {
			return c.Role == role && slices.ContainsFunc(c.ReadOnlyCommands, func(command string) bool {
				command = strings.TrimSpace(strings.ReplaceAll(command, windowMark, window))
				return command != "" && refusal(command) == ""
			})
		})
		if !readable {
			plan.Blind = append(plan.Blind, role)
		}
	}
	prompt := strings.NewReplacer("{{app}}", app.Name, "{{window}}", window).Replace(loop.Body)
	permitted := "\n## Permitted commands\n\n"
	if len(plan.Allow) == 0 {
		permitted += "None recorded beyond `cstl`.\n"
	}
	for _, command := range plan.Allow {
		permitted += "    " + command + "\n"
	}
	// The context repo is shared, so what goes into a prompt is redacted like any answer.
	plan.Prompt = shared.Redact(prompt) + permitted
	return plan, nil
}

// build finds the loop and the app and plans the run.
func build(x *query.Index, request model.LoopRequest) (model.Loop, model.AppView, every, model.LoopPlan, error) {
	var (
		app      model.AppView
		interval every
		plan     model.LoopPlan
	)
	loop, err := repo.FindLoop(request.ContextDir, request.Loop)
	if err != nil {
		return loop, app, interval, plan, err
	}
	text := request.Every
	if text == "" {
		text = loop.Every
	}
	if interval, err = parseEvery(text); err != nil {
		return loop, app, interval, plan, err
	}
	if app, err = resolveApp(x, request.App); err != nil {
		return loop, app, interval, plan, err
	}
	plan, err = Plan(x, loop, app, interval.window())
	return loop, app, interval, plan, err
}
