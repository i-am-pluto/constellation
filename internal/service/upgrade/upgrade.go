// Package upgrade replaces this installation with the latest release, by running that release's installer.
package upgrade

import (
	"bytes"
	"context"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"constellation/internal/model"
	"constellation/internal/shared"
)

const (
	// envInstallURL points at another installer, for a mirror or a test.
	envInstallURL = "CSTL_INSTALL_URL"
	installURL    = "https://github.com/i-am-pluto/constellation/releases/latest/download/install.sh"
	fetchTimeout  = time.Minute
)

// A published installer names the one release it installs.
var pinned = regexp.MustCompile(`(?m)^pinned=v(\d+\.\d+\.\d+)$`)

// Latest is the newest release and the installer that puts it there.
func Latest() (version string, script []byte, err error) {
	url := os.Getenv(envInstallURL)
	if url == "" {
		url = installURL
	}
	ctx, cancel := context.WithTimeout(context.Background(), fetchTimeout)
	defer cancel()
	var stderr bytes.Buffer
	cmd := exec.CommandContext(ctx, "curl", "-fsSL", url)
	cmd.Stderr, cmd.WaitDelay = &stderr, time.Second
	script, err = cmd.Output()
	if err != nil {
		failed := model.Errorf(model.CodeUnavailable, "cannot download %s: %v %s", url, err, strings.TrimSpace(stderr.String()))
		failed.Retryable = true
		return "", nil, failed
	}
	found := pinned.FindSubmatch(script)
	if found == nil {
		return "", nil, model.Errorf(model.CodeUnavailable, "%s is not the installer of a release", url)
	}
	return string(found[1]), script, nil
}

// Newer says whether version a comes after b, both as MAJOR.MINOR.PATCH.
func Newer(a, b string) bool {
	numbers := func(version string) []int {
		var out []int
		for _, part := range strings.Split(version, ".") {
			n, _ := strconv.Atoi(part)
			out = append(out, n)
		}
		return out
	}
	return slices.Compare(numbers(a), numbers(b)) > 0
}

// Installed is the coding agents that have the cstl skill, where install.sh puts it.
func Installed() []string {
	home := shared.HomeDir()
	dir := func(env string, fallback ...string) string {
		if set := os.Getenv(env); env != "" && set != "" {
			return set
		}
		return filepath.Join(append([]string{home}, fallback...)...)
	}
	var out []string
	for _, h := range []struct{ name, dir string }{
		{"claude", dir("CLAUDE_CONFIG_DIR", ".claude")},
		{"codex", dir("CODEX_HOME", ".codex")},
		{"omp", dir("", ".omp", "agent")},
		{"pi", dir("PI_CODING_AGENT_DIR", ".pi", "agent")},
	} {
		if _, err := os.Stat(filepath.Join(h.dir, "skills", shared.CLIName, "SKILL.md")); err == nil {
			out = append(out, h.name)
		}
	}
	return out
}

// Run runs the installer for those coding agents, over the running binary. What it says goes to out.
func Run(script []byte, harnesses []string, out io.Writer) error {
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := exec.Command("sh", "-s", "--", "--for", strings.Join(harnesses, ","))
	cmd.Stdin, cmd.Stdout, cmd.Stderr = bytes.NewReader(script), out, out
	cmd.Env = append(os.Environ(), "CSTL_BIN_DIR="+filepath.Dir(executable), "CSTL_VERSION=")
	if err := cmd.Run(); err != nil {
		return model.Errorf(model.CodeUnavailable, "the installer failed: %v", err)
	}
	return nil
}
