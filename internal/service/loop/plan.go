// Package loop runs prompts against an app again and again: what a run may do, when cron starts it
// and where its reports go.
package loop

import (
	"fmt"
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
	// maxAllowed keeps the rules and the prompt of a run within what a harness takes.
	maxAllowed = 200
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

// recordedCommand is a command of an app, filled in for one place it runs, or as written with why it
// could not be.
type recordedCommand struct {
	text, why string
	// role is set for a command of the app's own connections.
	role string
}

// commandsOf is the recorded commands of the app, what it links to and what its dependencies show.
// Each is filled in from the placement of the app that records it.
func commandsOf(x *query.Index, app model.AppView, window string) ([]recordedCommand, error) {
	var commands []recordedCommand
	expand := query.NewExpander(x.ContextDir)
	add := func(owner model.AppView, role string, where map[string][]string, written []string) {
		for _, template := range written {
			template = strings.ReplaceAll(template, windowMark, window)
			expanded, why := expand.Expand(owner.Placement, where, template)
			if why != "" {
				commands = append(commands, recordedCommand{text: template, why: why, role: role})
			}
			for _, command := range expanded {
				commands = append(commands, recordedCommand{text: strings.TrimSpace(command), role: role})
			}
		}
	}
	for _, c := range app.Connections {
		add(app, c.Role, c.Where, c.ReadOnlyCommands)
	}
	for _, l := range app.Links {
		// A link that a connection stands for carries its where.
		add(app, "", l.Where, l.ReadOnlyCommands)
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
				add(dependency, "", c.Where, c.ReadOnlyCommands)
			}
		}
	}
	return commands, nil
}

// Plan is the prompt and the commands of a loop for an app, as they would be now.
func Plan(x *query.Index, loop model.Loop, app model.AppView, window string) (model.LoopPlan, error) {
	var plan model.LoopPlan
	commands, err := commandsOf(x, app, window)
	if err != nil {
		return plan, err
	}
	readable := map[string]bool{}
	over := 0
	for _, command := range commands {
		why := command.why
		if why == "" {
			why = refusal(command.text)
		}
		listed := slices.Contains(plan.Allow, command.text)
		if why == "" && !listed && len(plan.Allow) == maxAllowed {
			why = fmt.Sprintf("a run is allowed at most %d commands", maxAllowed)
			over++
		}
		switch {
		case why != "":
			skipped := model.SkippedCommand{Command: shared.RedactCommand(command.text), Why: why}
			if !slices.Contains(plan.Skipped, skipped) {
				plan.Skipped = append(plan.Skipped, skipped)
			}
		case command.text != "":
			readable[command.role] = true
			if !listed {
				plan.Allow = append(plan.Allow, command.text)
			}
		}
	}
	for _, role := range healthRoles {
		if !readable[role] {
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
	// Without this a run would take what it was given for everything there is.
	if over > 0 {
		permitted += fmt.Sprintf("\n%d recorded commands are over the limit and left out: report what they would read as not checked.\n", over)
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
