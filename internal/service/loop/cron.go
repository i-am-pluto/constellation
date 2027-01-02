package loop

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"

	"constellation/internal/model"
)

const defaultHour = 9

var (
	everyPattern = regexp.MustCompile(`^([1-9][0-9]?)([mhd])$`)
	atPattern    = regexp.MustCompile(`^([01]?[0-9]|2[0-3]):([0-5][0-9])$`)
)

// every is an interval cron can keep exactly.
type every struct {
	count int
	unit  string
}

func (e every) String() string { return strconv.Itoa(e.count) + e.unit }

// window is how far a run looks back: as far as the previous run.
func (e every) window() string {
	if e.unit == "d" {
		return strconv.Itoa(24*e.count) + "h"
	}
	return e.String()
}

func parseEvery(text string) (every, error) {
	if m := everyPattern.FindStringSubmatch(text); m != nil {
		e := every{unit: m[2]}
		e.count, _ = strconv.Atoi(m[1])
		switch {
		case e.unit == "m" && e.count < 60 && 60%e.count == 0,
			e.unit == "h" && e.count < 24 && 24%e.count == 0,
			e.unit == "d" && (e.count == 1 || e.count == 7):
			return e, nil
		}
	}
	return every{}, model.Errorf(model.CodeUsage, "--every %q: use minutes that divide an hour, hours that divide a day, 1d or 7d (weekly)", text)
}

// cron is the five time fields; at is HH:MM for daily and weekly runs, weekly ones on Monday.
func (e every) cron(at string) (string, error) {
	if e.unit != "d" {
		if at != "" {
			return "", model.Errorf(model.CodeUsage, "--at applies to 1d and 7d only")
		}
		if e.unit == "m" {
			return fmt.Sprintf("*/%d * * * *", e.count), nil
		}
		return fmt.Sprintf("0 */%d * * *", e.count), nil
	}
	hour, minute := defaultHour, 0
	if at != "" {
		m := atPattern.FindStringSubmatch(at)
		if m == nil {
			return "", model.Errorf(model.CodeUsage, "--at must be HH:MM")
		}
		hour, _ = strconv.Atoi(m[1])
		minute, _ = strconv.Atoi(m[2])
	}
	weekday := "*"
	if e.count == 7 {
		weekday = "1"
	}
	return fmt.Sprintf("%d %d * * %s", minute, hour, weekday), nil
}

func shellQuote(text string) string { return "'" + strings.ReplaceAll(text, "'", `'\''`) + "'" }

// crontabLines is the user's crontab. Only "no crontab" counts as empty: writing after any other
// failure would delete the user's jobs.
func crontabLines() ([]string, error) {
	var stdout, stderr bytes.Buffer
	cmd := exec.Command("crontab", "-l")
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Run(); err != nil {
		if strings.Contains(stderr.String(), "no crontab") {
			return nil, nil
		}
		return nil, cronError(err, stderr.String())
	}
	text := strings.TrimSuffix(stdout.String(), "\n")
	if text == "" {
		return nil, nil
	}
	return strings.Split(text, "\n"), nil
}

func cronError(err error, output string) error {
	if errors.Is(err, exec.ErrNotFound) {
		return model.Errorf(model.CodeUnavailable, "crontab: not found; install cron, or run `cstl loop run` from your own scheduler")
	}
	return model.Errorf(model.CodeUnavailable, "crontab: %v: %s", err, strings.TrimSpace(output))
}

// cronLock keeps two cstl processes from each writing the crontab without the other's line.
func cronLock() (func() error, error) {
	if err := os.MkdirAll(stateDir(), 0o700); err != nil {
		return nil, err
	}
	file, err := os.OpenFile(filepath.Join(stateDir(), "cron.lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(file.Fd()), syscall.LOCK_EX); err != nil {
		file.Close()
		return nil, err
	}
	return file.Close, nil
}

// setCronLine replaces the line ending in tag, or removes it when line is "". found says there was one.
func setCronLine(tag, line string) (found bool, err error) {
	lines, err := crontabLines()
	if err != nil {
		return false, err
	}
	var kept []string
	for _, l := range lines {
		if strings.HasSuffix(l, " "+tag) {
			found = true
			continue
		}
		kept = append(kept, l)
	}
	if line != "" {
		kept = append(kept, line+" "+tag)
	} else if !found {
		return false, nil
	}
	var stderr bytes.Buffer
	cmd := exec.Command("crontab", "-")
	cmd.Stdin, cmd.Stderr = strings.NewReader(strings.Join(append(kept, ""), "\n")), &stderr
	if err := cmd.Run(); err != nil {
		return found, cronError(err, stderr.String())
	}
	return found, nil
}
