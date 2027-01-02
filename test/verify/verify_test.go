package verify_test

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/service/verify"
)

// contextRepo is a context whose app `hub` records the commands in a connection, and `other` its own in
// a link. The working directory is a new one, returned for the files the commands would make.
func contextRepo(t *testing.T, commands ...string) (dir, work string) {
	t.Helper()
	dir, work = t.TempDir(), t.TempDir()
	t.Setenv("CSTL_DB", filepath.Join(t.TempDir(), "index.db"))
	t.Chdir(work)
	list, err := json.Marshal(commands)
	if err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(dir, "workspace.yml"), "")
	write(t, filepath.Join(dir, "apps/hub.md"), "---\nname: hub\naliases: [the-hub]\nconnections:\n"+
		"  - { role: logs, connector: c, read_only_commands: "+string(list)+" }\n---\n")
	write(t, filepath.Join(dir, "apps/other.md"), "---\nname: other\nlinks:\n"+
		"  - { to: hub, read_only_commands: [\"echo other\"] }\n---\n")
	return dir, work
}

func write(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

func find(t *testing.T, dir, app, command string) (found verify.Runnable, err error) {
	t.Helper()
	opened := query.WithFresh(dir, func(x *query.Index) error {
		found, err = verify.Find(x, app, command)
		return nil
	})
	if opened != nil {
		t.Fatal(opened)
	}
	return found, err
}

func list(t *testing.T, dir, app string) []model.VerifyCommand {
	t.Helper()
	var out any
	if err := query.WithFresh(dir, func(x *query.Index) (err error) {
		out, err = verify.List(x, app, "", "")
		return err
	}); err != nil {
		t.Fatal(err)
	}
	return out.(*model.VerifyList).Commands
}

// run is `verify run` of a command that hub records, within limit.
func run(t *testing.T, dir, command string, limit time.Duration) model.VerifyRun {
	t.Helper()
	found, err := find(t, dir, "hub", command)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	out, err := found.Run(ctx)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func absent(t *testing.T, path string) {
	t.Helper()
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("%s was made: %v", path, err)
	}
}

func refused(t *testing.T, err error, code string) {
	t.Helper()
	var coded *model.Error
	if !errors.As(err, &coded) || coded.Code != code {
		t.Errorf("err = %v, want %s", err, code)
	}
}

func TestVerifyListsWithoutRunning(t *testing.T) {
	dir, work := contextRepo(t, "touch marker", "no-such-program x", "./local.sh", "X=1 touch marker")
	got := list(t, dir, "the-hub")
	if len(got) != 4 {
		t.Fatalf("commands = %+v", got)
	}
	want := model.VerifyCommand{Command: "touch marker", Role: "logs", Runnable: true, Run: "cstl verify run 'hub' 'touch marker'"}
	if first := got[0]; first != want {
		t.Errorf("first = %+v", first)
	}
	for _, c := range got[1:] {
		if c.Runnable || c.Why == "" || c.Run != "" {
			t.Errorf("%+v is runnable", c)
		}
	}
	if link := list(t, dir, "other"); len(link) != 1 || link[0].To != "hub" || link[0].Role != "" {
		t.Errorf("link = %+v", link)
	}
	absent(t, filepath.Join(work, "marker"))
}

func TestVerifyRunsOnlyTheExactRecordedCommand(t *testing.T) {
	dir, work := contextRepo(t, `touch "made it"`)
	for _, command := range []string{
		`touch "made it" marker`, `touch "made it" `, `touch 'made it'`, "touch", "echo other", "",
	} {
		_, err := find(t, dir, "hub", command)
		refused(t, err, model.CodeNotFound)
	}
	_, err := find(t, dir, "nobody", `touch "made it"`)
	refused(t, err, model.CodeNotFound)
	absent(t, filepath.Join(work, "marker"))
	absent(t, filepath.Join(work, "made it"))

	if out := run(t, dir, `touch "made it"`, time.Minute); !out.OK || out.App != "hub" {
		t.Errorf("run = %+v", out)
	}
	if _, err := os.Stat(filepath.Join(work, "made it")); err != nil {
		t.Error(err)
	}
}

func TestVerifyRefusesShellSyntax(t *testing.T) {
	commands := []string{
		"touch marker | cat", "true & touch marker", "true; touch marker", "touch marker < x", "touch a > marker",
		"echo $(touch marker)", "echo $HOME", "echo `touch marker`", "echo (marker)", `touch mar\ker`,
		`touch "mar\ker"`, "true\ntouch marker", "touch 'a\nmarker'", "touch marker\r", `touch "marker`, "   ",
		"touch marker --password=hunter2", "touch [redacted]",
		// Double quotes would expand these in a shell.
		`echo "$(touch marker)"`, `echo "$HOME"`, "echo \"`touch marker`\"",
		// What does not print hides what is approved.
		"touch \u202emarker", "touch mar\u200bker", "touch\u00a0marker", "touch '\x1b[2Kmarker'",
		// A shell would expand these.
		"touch ~/marker", "touch marker*", "touch marke?", "touch {a,marker}", "touch a{1..3}",
		"sudo touch marker", "doas touch marker", "su -c 'touch marker'",
	}
	dir, work := contextRepo(t, commands...)
	got := list(t, dir, "hub")
	if len(got) != len(commands) {
		t.Fatalf("commands = %+v", got)
	}
	for i, c := range got {
		if c.Runnable || c.Why == "" {
			t.Errorf("%q is runnable", commands[i])
		}
		_, err := find(t, dir, "hub", commands[i])
		refused(t, err, model.CodeConflict)
	}
	for _, name := range []string{"marker", "a"} {
		absent(t, filepath.Join(work, name))
	}
}

// Quoted shell characters are arguments, and stdin is empty.
func TestVerifyPassesQuotedTextAsItIs(t *testing.T) {
	quoted := `printf "%s," "a|b;c" '$(id) > x' d"e f"g '' a~ '~ * ? {a,b}'`
	dir, work := contextRepo(t, quoted, "cat")
	if out := run(t, dir, quoted, time.Minute); out.Output != "a|b;c,$(id) > x,de fg,,a~,~ * ? {a,b}," {
		t.Errorf("output = %q", out.Output)
	}
	if out := run(t, dir, "cat", 5*time.Second); !out.OK || out.Output != "" {
		t.Errorf("cat = %+v", out)
	}
	absent(t, filepath.Join(work, "x"))
}

func TestVerifyTimesOutAndKillsChildren(t *testing.T) {
	slow := `sh -c '(sleep 1; touch late) & sleep 30'`
	left := `sh -c '(sleep 1; touch left) & echo done'`
	dir, work := contextRepo(t, slow, left)
	start := time.Now()
	if out := run(t, dir, slow, 200*time.Millisecond); !out.TimedOut || out.OK {
		t.Errorf("slow = %+v", out)
	}
	// A child that outlives a command which ended well must not hold the answer, nor survive it.
	if out := run(t, dir, left, 20*time.Second); out.TimedOut || !out.OK || out.Output != "done\n" {
		t.Errorf("left = %+v", out)
	}
	if took := time.Since(start); took > 10*time.Second {
		t.Fatalf("took %v", took)
	}
	time.Sleep(1500 * time.Millisecond)
	absent(t, filepath.Join(work, "late"))
	absent(t, filepath.Join(work, "left"))
}

func TestVerifyRedactsAndTruncatesOutput(t *testing.T) {
	dir, work := contextRepo(t, "cat out", "cat cut")
	write(t, filepath.Join(work, "out"), "head\n"+strings.Repeat("x", 10_000)+"\npassword=hunter2\nend\n")
	out := run(t, dir, "cat out", time.Minute)
	if !out.Truncated || len(out.Output) > 4<<10 || !strings.HasSuffix(out.Output, "password=[redacted]\nend\n") ||
		strings.Contains(out.Output, "head") {
		t.Errorf("truncated %v, %d bytes, tail %q", out.Truncated, len(out.Output), out.Output[max(0, len(out.Output)-40):])
	}
	// The cap falls inside the secret, after the name that gives it away.
	write(t, filepath.Join(work, "cut"), "password="+strings.Repeat("Zq9", 100)+"\n"+strings.Repeat("y\n", 1950))
	if out = run(t, dir, "cat cut", time.Minute); strings.Contains(out.Output, "Zq9") {
		t.Errorf("secret in %q", out.Output[:100])
	}
	// One line longer than what is held: nothing of it can be shown, and the answer says so.
	write(t, filepath.Join(work, "cut"), "password="+strings.Repeat("Zq9", 100_000)+"\n")
	if out = run(t, dir, "cat cut", time.Minute); !strings.Contains(out.Output, "longer than 64 KiB") ||
		strings.Contains(out.Output, "Zq9") || !out.Truncated {
		t.Errorf("output = %q, truncated %v", out.Output[:min(len(out.Output), 100)], out.Truncated)
	}
	// More than is held in memory: the line that lost its start is not shown.
	write(t, filepath.Join(work, "cut"), "password="+strings.Repeat("Zq9", 100_000)+"\nlast\n")
	if out = run(t, dir, "cat cut", time.Minute); out.Output != "last\n" || !out.Truncated {
		t.Errorf("output = %d bytes, truncated %v", len(out.Output), out.Truncated)
	}
}

func TestVerifyReportsNonZeroExit(t *testing.T) {
	command := `sh -c 'echo to-out; echo to-err >&2; exit ` + strconv.Itoa(7) + `'`
	dir, _ := contextRepo(t, command)
	out := run(t, dir, command, time.Minute)
	if out.OK || out.ExitCode != 7 || out.TimedOut || out.Truncated || out.Output != "to-out\nto-err\n" ||
		out.Command != command || out.DurationMS < 0 {
		t.Errorf("run = %+v", out)
	}
}
