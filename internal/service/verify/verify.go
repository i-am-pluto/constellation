// Package verify runs the read-only commands an app records, to tell whether they still work. Their
// text comes from a shared repo: only a command exactly as recorded runs, and never through a shell.
package verify

import (
	"os/exec"
	"slices"
	"strings"
	"unicode"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
)

const (
	// shellSyntax is what, unquoted, a shell would act on or expand rather than pass to the program.
	shellSyntax = "|&;<>$()`*?{"
	// expandedInDouble is what a shell still acts on inside double quotes.
	expandedInDouble = "$`"
)

// elevating programs would run the record as another user, and what they start cannot be killed.
var elevating = []string{"sudo", "doas", "su"}

// quote is the text as one shell word that stands for exactly itself.
func quote(text string) string { return "'" + strings.ReplaceAll(text, "'", `'\''`) + "'" }

// recorded is the app's commands: from its connections, then its links, each filled in for every place
// the app runs, and last those that look the places up. One that cannot be filled in is listed as it
// is written, with Why.
func recorded(expand query.Expander, app model.App) []model.VerifyCommand {
	out := []model.VerifyCommand{}
	add := func(entry model.VerifyCommand, where map[string][]string, template string) {
		commands, why := expand.Expand(app.Placement, where, template)
		if why != "" {
			entry.Command, entry.Why = template, why
			out = append(out, entry)
		}
		for _, command := range commands {
			entry.Command, entry.Template = command, ""
			if command != template {
				entry.Template = template
			}
			out = append(out, entry)
		}
	}
	for _, c := range app.Connections {
		for _, command := range c.ReadOnlyCommands {
			add(model.VerifyCommand{Role: c.Role}, c.Where, command)
		}
	}
	for _, l := range app.Links {
		for _, command := range l.ReadOnlyCommands {
			add(model.VerifyCommand{To: l.To}, nil, command)
		}
	}
	if p := app.Placement; p != nil && p.Lookup != nil {
		for _, command := range p.Lookup.ReadOnlyCommands {
			out = append(out, model.VerifyCommand{Command: command, For: "placement", Why: query.LookupRefusal(command)})
		}
	}
	return out
}

// narrowed is the commands of one role or one linked app, named as `how` takes them. Those that look
// the placement up belong to `runtime`.
func narrowed(commands []model.VerifyCommand, names query.AppNames, only string) []model.VerifyCommand {
	app, isApp := names.Resolve(only)
	return slices.DeleteFunc(commands, func(c model.VerifyCommand) bool {
		to, known := names.Resolve(c.To)
		return !strings.EqualFold(c.Role, only) && !(c.To != "" && (strings.EqualFold(c.To, only) || isApp && known && to == app)) &&
			!(c.For == "placement" && strings.EqualFold(only, model.RuntimeRole))
	})
}

// List answers with a *model.VerifyList or a *model.NotFound. It runs nothing. contextDir is the
// `--context` the question was asked with, which the `verify run` lines then repeat.
func List(x *query.Index, name, only, contextDir string) (out any, err error) {
	err = x.Snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		slug, ok := names.Resolve(name)
		if !ok {
			out, err = x.NotFound(name, names)
			return err
		}
		app, err := x.App(slug)
		commands := recorded(query.NewExpander(x.ContextDir), app)
		var warnings []string
		if only != "" {
			commands = narrowed(commands, names, only)
			if len(commands) == 0 {
				warnings = []string{"no recorded command is for that role or app; `" + shared.CLIName + " verify " + slug + "` lists all"}
			}
		}
		flag := ""
		if contextDir != "" {
			flag = " --context " + quote(contextDir)
		}
		for i := range commands {
			c := &commands[i]
			if c.Why == "" {
				_, c.Why = argv(c.Command)
			}
			if c.Runnable = c.Why == ""; c.Runnable {
				c.Run = shared.CLIName + " verify run " + quote(slug) + " " + quote(c.Command) + flag
			}
			c.Command, c.Template = shared.RedactCommand(c.Command), shared.RedactCommand(c.Template)
		}
		out = &model.VerifyList{App: slug, Commands: commands, Warnings: warnings}
		return err
	})
	return out, err
}

// Runnable is a command an app records that can be run. Only Find makes one.
type Runnable struct {
	app, command string
	argv         []string
}

// Find is the command of the app that equals command byte for byte.
func Find(x *query.Index, name, command string) (found Runnable, err error) {
	err = x.Snapshot(func() error {
		names, err := x.AppNames()
		if err != nil {
			return err
		}
		slug, ok := names.Resolve(name)
		if !ok {
			failure := model.Errorf(model.CodeNotFound, "no app %q", name)
			failure.Suggestions = names.Suggest(name)
			return failure
		}
		app, err := x.App(slug)
		if err != nil {
			return err
		}
		for _, c := range recorded(query.NewExpander(x.ContextDir), app) {
			if c.Command != command {
				continue
			}
			args, why := []string(nil), c.Why
			if why == "" {
				args, why = argv(c.Command)
			}
			if why != "" {
				return model.Errorf(model.CodeConflict, "the command cannot be run: %s", why)
			}
			found = Runnable{app: slug, command: c.Command, argv: args}
			return nil
		}
		return model.Errorf(model.CodeNotFound, "app %s records no such command; `%s verify %s` lists them", slug, shared.CLIName, slug)
	})
	return found, err
}

// argv is the command as a program and its arguments, or why it cannot be run.
func argv(command string) (args []string, why string) {
	// An answer shows such a command redacted, so whoever approved it would not have seen it.
	if strings.Contains(shared.RedactCommand(command), shared.Redacted) {
		return nil, "it holds a secret or " + shared.Redacted
	}
	args, why = split(command)
	switch {
	case why != "":
		return nil, why
	case len(args) == 0:
		return nil, "it is empty"
	// A path would run a file of whatever directory this is.
	case strings.ContainsRune(args[0], '/'):
		return nil, "the program must be a name on PATH, not a path"
	case slices.Contains(elevating, args[0]):
		return nil, args[0] + " runs it as another user"
	}
	if _, err := exec.LookPath(args[0]); err != nil {
		return nil, args[0] + " is not a program on PATH"
	}
	return args, ""
}

// hidden says whether a character would not show, or not as itself, to whoever approves the command.
func hidden(c rune) bool {
	// Some fillers and selectors count as printable and still show nothing.
	return c == '\\' || (c != '\t' && !unicode.IsPrint(c)) ||
		unicode.In(c, unicode.Other_Default_Ignorable_Code_Point, unicode.Variation_Selector)
}

// split cuts at unquoted blanks and removes the quotes. Nothing is expanded, and what a shell would
// do more with than that is refused.
func split(command string) (args []string, why string) {
	if strings.ContainsFunc(command, hidden) {
		return nil, "it has a backslash or a character that does not print, such as a line break"
	}
	var word strings.Builder
	var open rune
	started := false
	for _, c := range command {
		switch {
		case open != 0:
			switch {
			case c == open:
				open = 0
			case open == '"' && strings.ContainsRune(expandedInDouble, c):
				return nil, "it needs a shell: " + string(c) + " in double quotes"
			default:
				word.WriteRune(c)
			}
		case c == '"' || c == '\'':
			open, started = c, true
		case c == ' ' || c == '\t':
			if started {
				args = append(args, word.String())
				word.Reset()
				started = false
			}
		case strings.ContainsRune(shellSyntax, c), c == '~' && !started:
			return nil, "it needs a shell: unquoted " + string(c)
		default:
			word.WriteRune(c)
			started = true
		}
	}
	if open != 0 {
		return nil, "a quote is not closed"
	}
	if started {
		args = append(args, word.String())
	}
	return args, ""
}
