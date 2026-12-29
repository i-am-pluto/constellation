package cli_test

// End-to-end tests: the command is built once and run against a copy of the fixtures.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

var binary string

func TestMain(m *testing.M) {
	os.Exit(buildAndRun(m))
}

func buildAndRun(m *testing.M) int {
	dir, err := os.MkdirTemp("", "cstl-bin-")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 1
	}
	defer os.RemoveAll(dir)
	binary = filepath.Join(dir, "cstl")
	if out, err := exec.Command("go", "build", "-o", binary, "constellation/cmd/cstl").CombinedOutput(); err != nil {
		fmt.Fprintf(os.Stderr, "build: %v\n%s", err, out)
		return 1
	}
	return m.Run()
}

// sandbox is a temporary root with a copy of the context; the command's environment stays inside it.
type sandbox struct {
	t       *testing.T
	root    string
	context string
	db      string
	path    string
	// env is added to the command's environment.
	env []string
}

func newSandbox(t *testing.T) *sandbox {
	t.Helper()
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	s := &sandbox{t: t, root: root, context: filepath.Join(root, "ctx"), db: filepath.Join(root, "index.db"),
		path: os.Getenv("PATH")}
	if err := os.CopyFS(s.context, os.DirFS("../../testdata/ctx")); err != nil {
		t.Fatal(err)
	}
	return s
}

type result struct {
	code           int
	stdout, stderr string
}

// exec runs the command in dir. It does not touch t, so goroutines may call it.
func (s *sandbox) exec(dir string, args ...string) (result, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	var stdout, stderr bytes.Buffer
	cmd := exec.CommandContext(ctx, binary, args...)
	cmd.Dir, cmd.Stdout, cmd.Stderr = dir, &stdout, &stderr
	// PWD is what a shell would set: it keeps the name of a symlinked directory.
	cmd.Env = []string{"PATH=" + s.path, "HOME=" + s.root, "PWD=" + dir,
		"CSTL_DB=" + s.db, "CSTL_CONTEXT=" + s.context}
	cmd.Env = append(cmd.Env, s.env...)
	err := cmd.Run()
	var exit *exec.ExitError
	if errors.As(err, &exit) && ctx.Err() == nil {
		err = nil
	}
	return result{cmd.ProcessState.ExitCode(), stdout.String(), stderr.String()}, err
}

func (s *sandbox) runIn(dir string, args ...string) result {
	s.t.Helper()
	out, err := s.exec(dir, args...)
	if err != nil {
		s.t.Fatalf("cstl %v: %v", args, err)
	}
	return out
}

func (s *sandbox) run(args ...string) result {
	s.t.Helper()
	return s.runIn(s.root, args...)
}

// ok runs a command that must succeed and returns its stdout.
func (s *sandbox) ok(args ...string) string {
	s.t.Helper()
	out := s.run(args...)
	if out.code != 0 {
		s.t.Fatalf("cstl %v: exit %d\nstdout: %s\nstderr: %s", args, out.code, out.stdout, out.stderr)
	}
	return out.stdout
}

// decode runs a command that must succeed and reads its JSON answer.
func decode[T any](s *sandbox, args ...string) T {
	s.t.Helper()
	var value T
	out := s.ok(args...)
	if err := json.Unmarshal([]byte(out), &value); err != nil {
		s.t.Fatalf("cstl %v: %v in %s", args, err, out)
	}
	return value
}

// exitCodes is the contract: which exit code goes with which error code.
var exitCodes = map[string]int{"usage": 2, "not_found": 3, "conflict": 4, "busy": 5, "unavailable": 5, "invalid_file": 1, "internal": 1}

// fails expects nothing on stdout, and an error whose message matches pattern with the exit code of its code.
func (s *sandbox) fails(pattern string, args ...string) {
	s.t.Helper()
	out := s.run(args...)
	var answer struct {
		Error struct{ Code, Message string }
	}
	err := json.Unmarshal([]byte(out.stderr), &answer)
	if want := exitCodes[answer.Error.Code]; err != nil || want == 0 || out.code != want || out.stdout != "" ||
		!regexp.MustCompile(pattern).MatchString(answer.Error.Message) {
		s.t.Errorf("cstl %q: exit %d, stdout %q, stderr %q; want an error matching %q",
			args, out.code, out.stdout, out.stderr, pattern)
	}
}

type mistake struct {
	pattern string
	args    []string
}

func (s *sandbox) failsAll(mistakes []mistake) {
	s.t.Helper()
	for _, m := range mistakes {
		s.fails(m.pattern, m.args...)
	}
}

// checkReports expects `check` to fail and its answer to match every pattern.
func (s *sandbox) checkReports(patterns ...string) {
	s.t.Helper()
	out := s.run("check")
	if out.code != 1 {
		s.t.Errorf("check: exit %d, want 1: %s%s", out.code, out.stdout, out.stderr)
	}
	for _, pattern := range patterns {
		if !regexp.MustCompile(pattern).MatchString(out.stdout) {
			s.t.Errorf("check does not report %q: %s", pattern, out.stdout)
		}
	}
}

// abs is the path of a slash-separated name below the root.
func (s *sandbox) abs(name string) string { return filepath.Join(s.root, filepath.FromSlash(name)) }

func (s *sandbox) writeMode(name, text string, mode os.FileMode) {
	s.t.Helper()
	s.mkdir(filepath.Dir(name))
	if err := os.WriteFile(s.abs(name), []byte(text), mode); err != nil {
		s.t.Fatal(err)
	}
}

func (s *sandbox) write(name, text string) {
	s.t.Helper()
	s.writeMode(name, text, 0o644)
}

func (s *sandbox) read(name string) string {
	s.t.Helper()
	text, err := os.ReadFile(s.abs(name))
	if err != nil {
		s.t.Fatal(err)
	}
	return string(text)
}

func (s *sandbox) exists(name string) bool {
	_, err := os.Lstat(s.abs(name))
	return err == nil
}

func (s *sandbox) mkdir(name string) {
	s.t.Helper()
	if err := os.MkdirAll(s.abs(name), 0o755); err != nil {
		s.t.Fatal(err)
	}
}

func (s *sandbox) symlink(target, name string) {
	s.t.Helper()
	if err := os.Symlink(s.abs(target), s.abs(name)); err != nil {
		s.t.Fatal(err)
	}
}

func assertContains(t *testing.T, text string, parts ...string) {
	t.Helper()
	for _, part := range parts {
		if !strings.Contains(text, part) {
			t.Errorf("missing %q in:\n%s", part, text)
		}
	}
}
