// install.sh and the skill's init.sh, run for real against a throwaway home.
package install_test

import (
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
)

const root = "../.."

func goEnv(t *testing.T, key string) string {
	t.Helper()
	out, err := exec.Command("go", "env", key).Output()
	if err != nil {
		t.Fatal(err)
	}
	return key + "=" + strings.TrimSpace(string(out))
}

// sandbox is a home nothing else uses; the Go caches stay the real ones.
func sandbox(t *testing.T) (home string, env []string) {
	home = t.TempDir()
	return home, []string{"HOME=" + home, "PATH=" + os.Getenv("PATH"), goEnv(t, "GOCACHE"), goEnv(t, "GOMODCACHE"),
		// Named, so that no test downloads the graph tool.
		"CSTL_CBM_BIN=unused"}
}

func sh(env []string, script string, args ...string) (string, error) {
	cmd := exec.Command("sh", append([]string{filepath.Join(root, script)}, args...)...)
	cmd.Env = env
	out, err := cmd.CombinedOutput()
	return string(out), err
}

func read(t *testing.T, path string) string {
	t.Helper()
	text, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(text)
}

func write(t *testing.T, path, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestInstallSetsUpEveryAgentAndCanRunAgain(t *testing.T) {
	home, env := sandbox(t)
	mine := "# My rules\n\nKeep it short.\n"
	// A symlinked instruction file, as dotfile setups have.
	write(t, filepath.Join(home, "dotfiles/CLAUDE.md"), mine)
	claude := filepath.Join(home, ".claude/CLAUDE.md")
	if err := os.MkdirAll(filepath.Dir(claude), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(home, "dotfiles/CLAUDE.md"), claude); err != nil {
		t.Fatal(err)
	}

	for range 2 {
		if out, err := sh(env, "install.sh", "--for", "all"); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	}

	// A rerun drops commands of an older release, keeps an edited agent and says so.
	stale := filepath.Join(home, ".claude/commands/cstl/old.md")
	write(t, stale, "old")
	agent := filepath.Join(home, ".claude/agents/tester.md")
	write(t, agent, "mine")
	rerun, err := sh(env, "install.sh", "--for", "claude")
	if err != nil || !strings.Contains(rerun, "kept your own tester agent") {
		t.Errorf("rerun with an edited agent: %v: %s", err, rerun)
	}
	if _, err := os.Stat(stale); err == nil {
		t.Error("a command of an older release stayed")
	}
	if got := read(t, agent); got != "mine" {
		t.Errorf("edited agent: %q", got)
	}

	for _, dir := range []string{".claude", ".codex", ".omp/agent", ".pi/agent"} {
		for _, file := range []string{"SKILL.md", "onboard.md", "learn.md", "instructions.md"} {
			read(t, filepath.Join(home, dir, "skills/cstl", file))
		}
		name := "AGENTS.md"
		if dir == ".claude" {
			name = "CLAUDE.md"
		}
		text := read(t, filepath.Join(home, dir, name))
		if n := strings.Count(text, "<!-- cstl:begin -->"); n != 1 {
			t.Errorf("%s: %d blocks", dir, n)
		}
		if dir == ".claude" && !strings.HasPrefix(text, mine+"\n<!-- cstl:begin -->") {
			t.Errorf("user text changed:\n%s", text)
		}
	}
	if info, err := os.Lstat(claude); err != nil || info.Mode()&os.ModeSymlink == 0 {
		t.Errorf("symlink replaced: %v", err)
	}
	here := exec.Command(filepath.Join(home, ".local/bin/cstl"), "here")
	here.Env, here.Dir = env, home
	out, err := here.Output()
	if err != nil || !strings.Contains(string(out), filepath.Join(home, "cstl-context")) {
		t.Errorf("context not recorded: %v %s", err, out)
	}

	if out, err := sh(env, "plugin/cstl/init.sh", "--remove", "claude"); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	if text := read(t, claude); text != mine {
		t.Errorf("remove left %q", text)
	}
}

func TestInstallClonesASharedContextAndKeepsIt(t *testing.T) {
	home, env := sandbox(t)
	team := t.TempDir()
	workspace := "repos:\n  orders: { path: ~/code/orders }\n"
	write(t, filepath.Join(team, "workspace.yml"), workspace)
	for _, args := range [][]string{{"init", "-q"}, {"add", "."}, {"-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"}} {
		cmd := exec.Command("git", append([]string{"-C", team}, args...)...)
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	}
	for _, args := range [][]string{{"--for", "pi", "--context", "file://" + team}, {"--for", "pi"}} {
		if out, err := sh(env, "install.sh", args...); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	}
	if got := read(t, filepath.Join(home, "cstl-context/workspace.yml")); got != workspace {
		t.Errorf("shared workspace.yml changed: %q", got)
	}
}

// The one-liner: the script on stdin, outside a checkout, taking a release instead of building.
func TestPipedInstallTakesTheLatestRelease(t *testing.T) {
	tagged := t.TempDir()
	for _, name := range []string{"SKILL.md", "init.sh", "instructions.md", "onboard.md", "learn.md", "setup.md", "commands/loop.md"} {
		write(t, filepath.Join(tagged, "plugin/cstl", name), read(t, filepath.Join(root, "plugin/cstl", name)))
	}
	for _, args := range [][]string{{"init", "-q"}, {"add", "."},
		{"-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"}, {"tag", "v9.0.0"}, {"tag", "v10.0.0"}} {
		if out, err := exec.Command("git", append([]string{"-C", tagged}, args...)...).CombinedOutput(); err != nil {
			t.Fatalf("%v: %s", err, out)
		}
	}
	releases := t.TempDir()
	name := "cstl-" + runtime.GOOS + "-" + runtime.GOARCH
	// Only the newest tag has a release, so picking any other fails.
	binary := filepath.Join(releases, "v10.0.0", name)
	build := exec.Command("go", "build", "-o", binary, "./cmd/cstl")
	build.Dir = root
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	sum := sha256.Sum256([]byte(read(t, binary)))
	sums := filepath.Join(releases, "v10.0.0/SHA256SUMS")

	// run pipes a script into sh from dir, or from the new home.
	run := func(script, dir string) (string, string, error) {
		home, env := sandbox(t)
		if dir == "" {
			dir = home
		}
		cmd := exec.Command("sh", "-s", "--", "--for", "claude,codex,omp")
		cmd.Stdin, cmd.Dir = strings.NewReader(script), dir
		cmd.Env = append(env, "CSTL_REPO_URL=file://"+tagged, "CSTL_RELEASE_URL=file://"+releases)
		out, err := cmd.CombinedOutput()
		return home, string(out), err
	}
	latest := read(t, filepath.Join(root, "install.sh"))
	pipe := func() (string, string, error) { return run(latest, "") }

	write(t, sums, fmt.Sprintf("%x  %s\n", sum, name))
	home, out, err := pipe()
	if err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	for _, file := range []string{"SKILL.md", "onboard.md", "learn.md", "setup.md"} {
		read(t, filepath.Join(home, ".codex/skills/cstl", file))
	}
	for _, file := range []string{".claude/commands/cstl/loop.md", ".omp/agent/commands/cstl:loop.md"} {
		read(t, filepath.Join(home, file))
	}
	if out, err := exec.Command(filepath.Join(home, ".local/bin/cstl"), "version").Output(); err != nil {
		t.Errorf("installed binary: %v %s", err, out)
	}

	// The published script keeps to its release when a newer tag appears, also when run inside a checkout.
	if out, err := exec.Command("git", "-C", tagged, "tag", "v11.0.0").CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	published := strings.Replace(latest, "\npinned=\n", "\npinned=v10.0.0\n", 1)
	if _, out, err := run(published, root); err != nil || !strings.Contains(out, "downloading cstl v10.0.0") {
		t.Errorf("published script: %v: %s", err, out)
	}

	write(t, sums, fmt.Sprintf("%x  %s\n", sha256.Sum256(nil), name))
	home, out, err = pipe()
	if err == nil {
		t.Errorf("accepted a wrong checksum: %s", out)
	}
	if _, err := os.Stat(filepath.Join(home, ".local/bin/cstl")); err == nil {
		t.Error("installed a binary that failed its checksum")
	}
}

func TestInstallRefusesBadInput(t *testing.T) {
	home, env := sandbox(t)
	if out, err := sh(env, "install.sh", "--for", "claude,vim"); err == nil {
		t.Errorf("accepted an unknown agent: %s", out)
	}
	if _, err := os.Stat(filepath.Join(home, ".local/bin/cstl")); err == nil {
		t.Error("built before checking the arguments")
	}

	broken := "keep\n<!-- cstl:begin -->\nalso keep\n"
	file := filepath.Join(home, ".codex/AGENTS.md")
	write(t, file, broken)
	if out, err := sh(env, "plugin/cstl/init.sh", "codex"); err == nil {
		t.Errorf("accepted a block with no end: %s", out)
	}
	if got := read(t, file); got != broken {
		t.Errorf("broken file was rewritten: %q", got)
	}
}

func TestInstallFetchesTheGraphTool(t *testing.T) {
	if _, err := exec.LookPath("codebase-memory-mcp"); err == nil {
		t.Skip("codebase-memory-mcp is on PATH")
	}
	pack := t.TempDir()
	write(t, filepath.Join(pack, "codebase-memory-mcp"), "#!/bin/sh\n")
	if err := os.Chmod(filepath.Join(pack, "codebase-memory-mcp"), 0o755); err != nil {
		t.Fatal(err)
	}
	release := t.TempDir()
	build := runtime.GOOS + "-" + runtime.GOARCH
	if runtime.GOOS == "linux" {
		build += "-portable"
	}
	archive := filepath.Join(release, "codebase-memory-mcp-"+build+".tar.gz")
	if out, err := exec.Command("tar", "-czf", archive, "-C", pack, "codebase-memory-mcp").CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	sum := fmt.Sprintf("%x", sha256.Sum256([]byte(read(t, archive))))
	script := read(t, filepath.Join(root, "install.sh"))

	for name, c := range map[string]struct {
		script string
		args   []string
		want   bool
	}{
		"fetched":        {regexp.MustCompile(`want=[0-9a-f]{64}`).ReplaceAllString(script, "want="+sum), nil, true},
		"wrong checksum": {script, nil, false},
		"refused":        {script, []string{"--no-graph"}, false},
	} {
		t.Run(name, func(t *testing.T) {
			home, env := sandbox(t)
			env = append(env, "CSTL_CBM_BIN=", "CSTL_CBM_URL=file://"+release)
			cmd := exec.Command("sh", append([]string{"-s", "--", "--for", "codex"}, c.args...)...)
			cmd.Stdin, cmd.Dir, cmd.Env = strings.NewReader(c.script), root, env
			out, err := cmd.CombinedOutput()
			if err != nil {
				t.Fatalf("%v: %s", err, out)
			}
			_, err = os.Stat(filepath.Join(home, ".local/bin/codebase-memory-mcp"))
			if got := err == nil; got != c.want {
				t.Errorf("installed = %v: %s", got, out)
			}
		})
	}
}
