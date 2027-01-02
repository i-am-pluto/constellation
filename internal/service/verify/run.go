package verify

import (
	"bytes"
	"context"
	"errors"
	"os/exec"
	"strings"
	"syscall"
	"time"

	"constellation/internal/model"
	"constellation/internal/shared"
)

const (
	// Timeout is the longest a command may run.
	Timeout   = 30 * time.Second
	maxOutput = 4 << 10
	// window is the output held to redact, far more than is answered: a secret cut from the name that
	// gives it away would not be recognized.
	window = 64 << 10
	// pipeDelay is how long a child that outlived the command may keep its output open.
	pipeDelay = 500 * time.Millisecond
)

// Run runs the command with nothing on stdin, for at most Timeout, and kills all it started.
// A command that fails is an answer, not an error.
func (r Runnable) Run(ctx context.Context) (model.VerifyRun, error) {
	ctx, cancel := context.WithTimeout(ctx, Timeout)
	defer cancel()
	var output tail
	killed := false
	cmd := exec.CommandContext(ctx, r.argv[0], r.argv[1:]...)
	cmd.Stdout, cmd.Stderr, cmd.WaitDelay = &output, &output, pipeDelay
	// A session of its own: one signal reaches the whole group, and nothing can prompt on the terminal.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	killGroup := func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	cmd.Cancel = func() error {
		killed = true
		return killGroup()
	}
	start := time.Now()
	if err := cmd.Start(); err != nil {
		return model.VerifyRun{}, model.Errorf(model.CodeUnavailable, "cannot start the command: %v", err)
	}
	// How it ended is read from ProcessState.
	_ = cmd.Wait()
	took := time.Since(start)
	// What it left running; there is usually nothing, which is an error to ignore.
	_ = killGroup()
	answer := model.VerifyRun{
		App: r.app, Command: r.command, ExitCode: cmd.ProcessState.ExitCode(), DurationMS: took.Milliseconds(),
		TimedOut: killed && errors.Is(ctx.Err(), context.DeadlineExceeded),
	}
	answer.OK = answer.ExitCode == 0 && !answer.TimedOut
	answer.Output, answer.Truncated = output.answer()
	return answer, nil
}

// tail keeps the end of what is written to it.
type tail struct {
	data []byte
	cut  bool
}

func (t *tail) Write(p []byte) (int, error) {
	t.data = append(t.data, p...)
	if len(t.data) > 2*window {
		t.trim()
	}
	return len(p), nil
}

func (t *tail) trim() {
	if len(t.data) > window {
		t.data = t.data[:copy(t.data, t.data[len(t.data)-window:])]
		t.cut = true
	}
}

// answer is the end of the output, redacted before it is cut to size, and whether any is missing.
func (t *tail) answer() (string, bool) {
	t.trim()
	data := t.data
	if t.cut {
		// The first line lost its start, and with it maybe what says it is a secret.
		if _, data, _ = bytes.Cut(data, []byte("\n")); len(data) == 0 {
			return "[left out: the last line is longer than 64 KiB]", true
		}
	}
	text := shared.Redact(string(data))
	if len(text) <= maxOutput {
		return text, t.cut
	}
	return strings.ToValidUTF8(text[len(text)-maxOutput:], ""), true
}
