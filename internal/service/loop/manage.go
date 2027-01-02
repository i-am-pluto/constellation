package loop

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// kept is the environment a run needs and cron does not give it.
var kept = []string{"PATH", "DBUS_SESSION_BUS_ADDRESS", "XDG_STATE_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "CSTL_DB"}

// List is every loop, with where this user has it scheduled. A schedule whose loop is gone still runs,
// so it is listed too.
func List(x *query.Index, contextDir string) ([]model.Loop, error) {
	loops, err := repo.ListLoops(contextDir)
	if err != nil {
		return nil, err
	}
	files, err := filepath.Glob(filepath.Join(loopDir("*", "*"), scheduleFile))
	if err != nil {
		return nil, err
	}
	for _, file := range files {
		s, err := Saved(filepath.Base(filepath.Dir(filepath.Dir(file))), filepath.Base(filepath.Dir(file)))
		if err != nil {
			return nil, err
		}
		i := slices.IndexFunc(loops, func(l model.Loop) bool { return l.Name == s.Loop })
		if i < 0 {
			i = len(loops)
			loops = append(loops, model.Loop{Name: s.Loop, Error: "no longer exists; its schedules still run"})
		}
		// An app or loop that is gone or broken leaves the schedule outdated, not the list unreadable.
		loops[i].Scheduled = append(loops[i].Scheduled, model.LoopSchedule{App: s.App, For: s.For, Every: s.Every,
			Outdated:   Outdated(x, s),
			LastReport: latestReport(s.App, s.Loop)})
	}
	return loops, nil
}

// Outdated says whether scheduling s again would save something else. A context that cannot be planned
// from counts as outdated.
func Outdated(x *query.Index, s Prepared) bool {
	_, _, _, plan, err := build(x, model.LoopRequest{ContextDir: s.Context, Loop: s.Loop, App: s.App, Every: s.Every})
	return err != nil || plan.Prompt != s.Prompt || !slices.Equal(plan.Allow, s.Allow)
}

// Show is the prompt as a run would get it now, for running the loop in a session.
func Show(x *query.Index, request model.LoopRequest) (string, error) {
	loop, app, _, plan, err := build(x, request)
	if err != nil {
		return "", err
	}
	previous := latestReport(app.Name, loop.Name)
	if previous == "" {
		previous = "none"
	}
	return strings.ReplaceAll(plan.Prompt, previousMark, previous), nil
}

func cronTag(app, loop string) string { return "# " + shared.CLIName + "-loop:" + app + ":" + loop }

// cronCommand is what cron runs. A % ends a cron command unless escaped.
func cronCommand(s Prepared) (string, error) {
	self, err := os.Executable()
	if err != nil {
		return "", err
	}
	var words []string
	for _, name := range kept {
		if value := os.Getenv(name); value != "" {
			words = append(words, name+"="+shellQuote(value))
		}
	}
	words = append(words, shellQuote(self), "loop", "run", s.Loop, "--app", s.App, "--scheduled", "--context", shellQuote(s.Context),
		">>"+shellQuote(filepath.Join(loopDir(s.App, s.Loop), "cron.log")), "2>&1")
	return strings.ReplaceAll(strings.Join(words, " "), "%", `\%`), nil
}

// Schedule saves what a run may do and adds the cron line that starts it. A dry run only says what would be.
func Schedule(x *query.Index, request model.LoopRequest) (*model.LoopResult, error) {
	loop, app, interval, plan, err := build(x, request)
	if err != nil {
		return nil, err
	}
	times, err := interval.cron(request.At)
	if err != nil {
		return nil, err
	}
	result := &model.LoopResult{Loop: loop.Name, App: app.Name, For: request.Harness, Cron: times, Allow: plan.Allow,
		Skipped: plan.Skipped, Blind: plan.Blind, Reports: loopDir(app.Name, loop.Name), Status: "would_schedule"}
	if _, err := exec.LookPath(request.Harness); err != nil {
		return nil, model.Errorf(model.CodeUnavailable, "%s: not found on PATH", request.Harness)
	}
	if request.DryRun {
		return result, nil
	}
	// The cron line and the state need an absolute context, since cron starts elsewhere.
	contextDir, err := filepath.Abs(request.ContextDir)
	if err != nil {
		return nil, err
	}
	s := Prepared{Loop: loop.Name, App: app.Name, Context: contextDir, For: request.Harness, Model: request.Model,
		Every: interval.String(), Prompt: plan.Prompt, Allow: plan.Allow, Notify: request.Notify}
	command, err := cronCommand(s)
	if err != nil {
		return nil, err
	}
	if err := install(s, times+" "+command); err != nil {
		return nil, err
	}
	result.Status = "scheduled"
	return result, nil
}

// install saves the schedule and its cron line together: when the crontab cannot be written, the
// schedule before stays.
func install(s Prepared, line string) error {
	unlock, err := cronLock()
	if err != nil {
		return err
	}
	defer unlock()
	before, err := readSchedule(s.App, s.Loop)
	if err != nil {
		// An unreadable one is being replaced.
		before = nil
	}
	if err := writeSchedule(s); err != nil {
		return err
	}
	if _, err := setCronLine(cronTag(s.App, s.Loop), line); err != nil {
		if before != nil {
			return errors.Join(err, writeSchedule(*before))
		}
		return errors.Join(err, os.Remove(filepath.Join(loopDir(s.App, s.Loop), scheduleFile)))
	}
	return nil
}

// Unschedule removes the cron line and the saved schedule; reports stay.
func Unschedule(x *query.Index, request model.LoopRequest) (*model.LoopResult, error) {
	if !model.NamePattern.MatchString(request.Loop) {
		return nil, model.Errorf(model.CodeNotFound, "no loop %q", request.Loop)
	}
	// A schedule outlives its app and its loop, so the name given is enough to remove it.
	name := scheduledName(x, request.App, request.Loop)
	if !model.NamePattern.MatchString(name) {
		return nil, model.Errorf(model.CodeNotFound, "no app %q", request.App)
	}
	unlock, err := cronLock()
	if err != nil {
		return nil, err
	}
	defer unlock()
	s, err := readSchedule(name, request.Loop)
	if err != nil {
		return nil, err
	}
	var found bool
	if found, err = setCronLine(cronTag(name, request.Loop), ""); err != nil {
		return nil, err
	}
	if s == nil && !found {
		return nil, model.Errorf(model.CodeNotFound, "loop %q is not scheduled for %q. Run: %s loops", request.Loop, name, shared.CLIName)
	}
	if s != nil {
		if err := os.Remove(filepath.Join(loopDir(name, request.Loop), scheduleFile)); err != nil {
			return nil, err
		}
	}
	return &model.LoopResult{Loop: request.Loop, App: name, Reports: loopDir(name, request.Loop), Status: "unscheduled"}, nil
}
