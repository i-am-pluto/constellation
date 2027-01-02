package routes

import (
	"fmt"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/loop"
	"constellation/internal/service/query"
)

func loopCommands() []Command {
	harnesses := strings.Join(model.Harnesses, "|")
	run := []string{"context", "app", "for", "model"}
	// --scheduled is what the cron line passes.
	return []Command{
		{Name: "loops", Group: "Loops", Summary: "every loop, and where you have it scheduled",
			flags: contextOnly, Run: loopsCommand},
		{Name: "loop show", Group: "Loops", synopsis: "<name> [--app <name>] [--every <interval>]",
			Summary: "the prompt of a run, for running it in this session",
			min:     1, max: 1, flags: []string{"context", "app", "every"}, Run: loopShowCommand},
		{Name: "loop run", Group: "Loops", synopsis: "<name> [--app <name>] [--for " + harnesses + "] [--model <model>]",
			Summary: "run it once headless and store the report",
			min:     1, max: 1, flags: append([]string{"scheduled"}, run...), Run: loopRunCommand},
		{Name: "loop schedule", Group: "Loops",
			synopsis: "<name> [--app <name>] [--every <interval>] [--at <HH:MM>] [--for " + harnesses + "] [--model <model>] [--notify <command>] [--dry-run]",
			Summary:  "run it from cron; --dry-run shows the commands a run may execute",
			min:      1, max: 1, flags: append([]string{"every", "at", "notify", "dry-run"}, run...), Run: loopScheduleCommand},
		{Name: "loop unschedule", Group: "Loops", synopsis: "<name> [--app <name>]", Summary: "stop running it from cron; reports stay",
			min: 1, max: 1, flags: []string{"context", "app"}, Run: loopUnscheduleCommand},
	}
}

// loopRequest reads the flags; the app defaults to the current directory's.
func loopRequest(args []string, f Flags) (model.LoopRequest, error) {
	dir, err := requireContextDir(f)
	if err != nil {
		return model.LoopRequest{}, err
	}
	request := model.LoopRequest{ContextDir: dir, Loop: args[0], App: ".", Harness: f.value("for"), Model: f.value("model"),
		Every: f.value("every"), At: f.value("at"), Notify: f.value("notify"), DryRun: f.Has("dry-run")}
	if f.Has("app") {
		request.App = f.value("app")
	}
	if f.Has("for") {
		_, err = parseChoice(request.Harness, "--for", model.Harnesses)
	}
	return request, err
}

// withLoop runs work with the request and an up to date index.
func withLoop(args []string, f Flags, work func(*query.Index, model.LoopRequest) error) error {
	request, err := loopRequest(args, f)
	if err != nil {
		return err
	}
	return withFreshIndex(f, func(x *query.Index) error { return work(x, request) })
}

func loopsCommand(_ []string, f Flags) error {
	var loops []model.Loop
	if err := withFreshIndex(f, func(x *query.Index) (err error) {
		loops, err = loop.List(x, x.ContextDir)
		return err
	}); err != nil {
		return err
	}
	return printJSON(map[string]any{"loops": loops})
}

// loopShowCommand prints the prompt as text, like `help files`.
func loopShowCommand(args []string, f Flags) error {
	var prompt string
	if err := withLoop(args, f, func(x *query.Index, request model.LoopRequest) (err error) {
		prompt, err = loop.Show(x, request)
		return err
	}); err != nil {
		return err
	}
	_, err := fmt.Print(prompt)
	return err
}

func loopRunCommand(args []string, f Flags) error {
	var (
		prepared loop.Prepared
		err      error
	)
	if f.Has("scheduled") {
		prepared, err = loop.Saved(f.value("app"), args[0])
		// Only to say so in the report: a context that cannot be read must not keep the run from reporting.
		if err == nil {
			flags := Flags{Values: map[string][]string{"context": {prepared.Context}}}
			if withFreshIndex(flags, func(x *query.Index) error {
				prepared.Outdated = loop.Outdated(x, prepared)
				return nil
			}) != nil {
				prepared.Outdated = true
			}
		}
	} else {
		// A run takes minutes, so the index is closed again before it starts.
		err = withLoop(args, f, func(x *query.Index, request model.LoopRequest) (err error) {
			prepared, err = loop.Prepare(x, request)
			return err
		})
	}
	if err != nil {
		return err
	}
	result, err := loop.Run(prepared)
	if err != nil {
		return err
	}
	return printJSON(result)
}

func loopScheduleCommand(args []string, f Flags) error {
	return withLoop(args, f, func(x *query.Index, request model.LoopRequest) error {
		if request.Harness == "" {
			request.Harness = model.Harnesses[0]
		}
		result, err := loop.Schedule(x, request)
		if err != nil {
			return err
		}
		return printJSON(result)
	})
}

func loopUnscheduleCommand(args []string, f Flags) error {
	return withLoop(args, f, func(x *query.Index, request model.LoopRequest) error {
		result, err := loop.Unschedule(x, request)
		if err != nil {
			return err
		}
		return printJSON(result)
	})
}
