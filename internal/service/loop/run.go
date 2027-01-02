package loop

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/shared"
)

const (
	runTimeout    = 20 * time.Minute
	notifyTimeout = time.Minute
	errorTail     = 2000
	timeStamp     = "20060102T150405Z"
)

// loopEnv is what the user put in `~/.config/cstl/loop.env` for runs: cron has no login environment.
func loopEnv() ([]string, error) {
	file, err := os.Open(filepath.Join(shared.HomeDir(), ".config", shared.CLIName, "loop.env"))
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer file.Close()
	var env []string
	lines := bufio.NewScanner(file)
	for lines.Scan() {
		line := strings.TrimPrefix(strings.TrimSpace(lines.Text()), "export ")
		if name, value, ok := strings.Cut(line, "="); ok && !strings.HasPrefix(line, "#") {
			env = append(env, name+"="+strings.Trim(value, `"'`))
		}
	}
	return env, lines.Err()
}

func ask(s Prepared, prompt, dir string) (string, error) {
	env, err := loopEnv()
	if err != nil {
		return "", err
	}
	// Away from any repo, so no project's settings widen what the run may do.
	work := filepath.Join(dir, "work")
	if err := os.MkdirAll(work, 0o700); err != nil {
		return "", err
	}
	ctx, cancel := context.WithTimeout(context.Background(), runTimeout)
	defer cancel()
	cmd, err := harnessCommand(ctx, s, prompt, work)
	if err != nil {
		return "", err
	}
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	// The run's own cstl answers from the same context.
	cmd.Env = append(append(os.Environ(), env...), model.EnvContext+"="+s.Context)
	err = cmd.Run()
	report := strings.TrimSpace(stdout.String())
	switch {
	case errors.Is(err, exec.ErrNotFound):
		return "", fmt.Errorf("%s: not found on PATH", s.For)
	case ctx.Err() != nil:
		return "", fmt.Errorf("%s did not finish within %s", s.For, runTimeout)
	case err != nil:
		output := strings.TrimSpace(stderr.String() + "\n" + report)
		if len(output) > errorTail {
			output = strings.ToValidUTF8(output[len(output)-errorTail:], "")
		}
		return "", fmt.Errorf("%s failed: %v: %s", s.For, err, shared.Redact(output))
	case report == "":
		return "", fmt.Errorf("%s printed no report", s.For)
	}
	return shared.Redact(report) + "\n", nil
}

// summary is the text above the report's first heading.
func summary(report string) string {
	head, _, _ := strings.Cut(report, "\n## ")
	return strings.TrimSpace(head)
}

func notify(command, text string) error {
	env, err := loopEnv()
	if err != nil {
		return fmt.Errorf("--notify command not run: %w", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), notifyTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, "sh", "-c", command)
	cmd.Stdin, cmd.WaitDelay = strings.NewReader(text+"\n"), time.Second
	cmd.Env = append(os.Environ(), env...)
	if out, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("--notify command failed: %v: %s", err, shared.Redact(strings.TrimSpace(string(out))))
	}
	return nil
}

// lock keeps two runs of one loop apart; the process's end releases it.
func lock(dir string) (func() error, error) {
	file, err := os.OpenFile(filepath.Join(dir, ".lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(file.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		file.Close()
		busy := model.Errorf(model.CodeBusy, "this loop is already running")
		busy.Retryable = true
		return nil, busy
	}
	return file.Close, nil
}

// Saved is the schedule cron runs, found by the names on its line and nothing in the context repo:
// a rename or a broken file there must neither change what runs nor keep it from reporting.
func Saved(app, loop string) (Prepared, error) {
	if model.NamePattern.MatchString(app) && model.NamePattern.MatchString(loop) {
		saved, err := readSchedule(app, loop)
		if err != nil {
			return Prepared{}, err
		}
		if saved != nil {
			return *saved, nil
		}
	}
	return Prepared{}, model.Errorf(model.CodeNotFound, "loop %q is not scheduled for %q. Run: %s loops", loop, app, shared.CLIName)
}

// scheduledName is the app a loop is scheduled under: the name as given, else the one it resolves to.
func scheduledName(x *query.Index, asked, loop string) string {
	if model.NamePattern.MatchString(asked) {
		if _, err := os.Stat(filepath.Join(loopDir(asked, loop), scheduleFile)); err == nil {
			return asked
		}
	}
	if app, err := resolveApp(x, asked); err == nil {
		return app.Name
	}
	return asked
}

// Prepare is the saved schedule, or for a loop that is not scheduled, what scheduling would save now.
func Prepare(x *query.Index, request model.LoopRequest) (Prepared, error) {
	if model.NamePattern.MatchString(request.Loop) {
		saved, err := Saved(scheduledName(x, request.App, request.Loop), request.Loop)
		var missing *model.Error
		switch {
		case err == nil:
			if request.Harness != "" {
				saved.For = request.Harness
			}
			if request.Model != "" {
				saved.Model = request.Model
			}
			return saved, nil
		case !errors.As(err, &missing) || missing.Code != model.CodeNotFound:
			return Prepared{}, err
		}
	}
	loop, app, interval, plan, err := build(x, request)
	if err != nil {
		return Prepared{}, err
	}
	contextDir, err := filepath.Abs(request.ContextDir)
	harness := request.Harness
	if harness == "" {
		harness = model.Harnesses[0]
	}
	return Prepared{Loop: loop.Name, App: app.Name, Context: contextDir, For: harness, Model: request.Model,
		Every: interval.String(), Prompt: plan.Prompt, Allow: plan.Allow, Notify: request.Notify}, err
}

// Run runs a prepared loop once and stores its report. A failed run leaves the latest report in
// place and still notifies, so that silence never reads as health.
func Run(s Prepared) (*model.LoopRun, error) {
	dir := loopDir(s.App, s.Loop)
	if err := os.MkdirAll(filepath.Join(dir, "reports"), 0o700); err != nil {
		return nil, err
	}
	unlock, err := lock(dir)
	if err != nil {
		return nil, err
	}
	defer unlock()
	previous := latestReport(s.App, s.Loop)
	if previous == "" {
		previous = "none"
	}
	result := &model.LoopRun{Loop: s.Loop, App: s.App, Status: "ran"}
	result.Report = filepath.Join(dir, "reports", time.Now().UTC().Format(timeStamp)+model.MarkdownExt)
	report, runErr := ask(s, strings.ReplaceAll(s.Prompt, previousMark, previous), dir)
	if runErr != nil {
		report = fmt.Sprintf("**%s: UNKNOWN** | the %s loop did not run\n%v\n", s.App, s.Loop, runErr)
	}
	if s.Outdated {
		report = strings.Replace(report, "\n", "\nThis loop, its app or its recorded commands changed since it was scheduled: schedule it again.\n", 1)
	}
	result.Summary = summary(report)
	if err := shared.WriteFileAtomically(result.Report, report); err != nil {
		return nil, errors.Join(runErr, err)
	}
	if runErr == nil {
		if err := shared.WriteFileAtomically(filepath.Join(dir, latestFile), report); err != nil {
			return nil, err
		}
	}
	var notifyErr error
	if s.Notify != "" {
		notifyErr = notify(s.Notify, result.Summary)
	}
	if runErr != nil {
		failure := model.Errorf(model.CodeUnavailable, "%v; see %s", errors.Join(runErr, notifyErr), result.Report)
		failure.Retryable = true
		return nil, failure
	}
	if notifyErr != nil {
		result.Note = notifyErr.Error()
	}
	return result, nil
}
