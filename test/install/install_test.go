// install.sh and the skill's init.sh, run for real against a throwaway home.
package install_test

import (
	"os"
	"os/exec"
	"path/filepath"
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
	return home, []string{"HOME=" + home, "PATH=" + os.Getenv("PATH"), goEnv(t, "GOCACHE"), goEnv(t, "GOMODCACHE")}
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

	for _, dir := range []string{".claude", ".codex", ".omp/agent", ".pi/agent"} {
		read(t, filepath.Join(home, dir, "skills/cstl/SKILL.md"))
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
