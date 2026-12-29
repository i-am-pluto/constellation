// Package graph runs codebase-memory-mcp and turns what it finds into links between apps.
// It never runs the tool's `install`.
package graph

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"

	"constellation/internal/repo"
	"constellation/internal/shared"
)

const (
	Version        = "0.13.0"
	Name           = "codebase-memory-mcp"
	DefaultTimeout = 10 * time.Minute
	versionTimeout = time.Minute
	maxOutput      = 64 << 20
	excerptLines   = 5
	excerptChars   = 600
)

var (
	logNoise    = regexp.MustCompile(`^level=(debug|info|warn)\b`)
	versionLine = regexp.MustCompile(`(?m)^` + Name + ` (\S+)`)
)

// Exec runs the pinned binary with these arguments and returns its stdout.
type Exec func(args []string) (string, error)

// excerpt is the end of the tool's output, without its log noise and without secrets.
func excerpt(text string) string {
	// Redacted before it is cut: a cut can remove the line that marks what follows as a secret.
	var lines []string
	for _, line := range strings.Split(shared.Redact(text), "\n") {
		if strings.TrimSpace(line) != "" && !logNoise.MatchString(line) {
			lines = append(lines, line)
		}
	}
	out := strings.Join(lines[max(0, len(lines)-excerptLines):], "\n")
	return strings.ToValidUTF8(out[max(0, len(out)-excerptChars):], "")
}

type capped struct {
	bytes.Buffer
	overflow func()
}

func (c *capped) Write(p []byte) (int, error) {
	if c.Len()+len(p) > maxOutput {
		c.overflow()
		return 0, errors.New("too much output")
	}
	return c.Buffer.Write(p)
}

func run(bin string, args []string, timeout time.Duration) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, bin, args...)
	tooMuch := false
	overflow := func() { tooMuch = true; cancel() }
	stdout, stderr := &capped{overflow: overflow}, &capped{overflow: overflow}
	cmd.Stdout, cmd.Stderr, cmd.WaitDelay = stdout, stderr, time.Second
	err := cmd.Run()
	if err == nil {
		return stdout.String(), nil
	}
	if errors.Is(err, exec.ErrNotFound) || errors.Is(err, fs.ErrNotExist) {
		return "", fmt.Errorf("cannot run %s; set %s to the %s binary", bin, repo.EnvGraphBin, Version)
	}
	reason := "failed (" + err.Error() + ")"
	var exit *exec.ExitError
	switch {
	case tooMuch:
		reason = "printed too much output"
	case errors.Is(ctx.Err(), context.DeadlineExceeded):
		reason = fmt.Sprintf("did not finish within %g s", timeout.Seconds())
	case errors.As(err, &exit):
		if status, ok := exit.Sys().(syscall.WaitStatus); ok && status.Signaled() {
			reason = "was killed by signal: " + status.Signal().String()
		} else {
			reason = fmt.Sprintf("failed (%d)", exit.ExitCode())
		}
	}
	if detail := excerpt(stderr.String() + "\n" + stdout.String()); detail != "" {
		reason += ": " + detail
	}
	return "", errors.New(Name + " " + reason)
}

// Connect finds the binary (`CSTL_CBM_BIN`, else PATH) and checks that it is the pinned version.
func Connect(timeout time.Duration) (Exec, error) {
	bin := os.Getenv(repo.EnvGraphBin)
	if bin == "" {
		bin = Name
	}
	output, err := run(bin, []string{"--version"}, min(timeout, versionTimeout))
	if err != nil {
		return nil, err
	}
	version := ""
	if m := versionLine.FindStringSubmatch(output); m != nil {
		version = m[1]
	}
	if version != Version {
		is := "not " + Name
		if version != "" {
			is = "version " + shared.Redact(version)
		}
		return nil, fmt.Errorf("%s is %s; version %s is required (set %s)", bin, is, Version, repo.EnvGraphBin)
	}
	return func(args []string) (string, error) { return run(bin, args, timeout) }, nil
}

const (
	cross             = "CROSS_HTTP_CALLS|CROSS_ASYNC_CALLS|CROSS_GRPC_CALLS|CROSS_GRAPHQL_CALLS|CROSS_TRPC_CALLS|CROSS_CHANNEL"
	local             = "HTTP_CALLS|ASYNC_CALLS|GRPC_CALLS|GRAPHQL_CALLS|TRPC_CALLS|EMITS"
	crossQueryColumns = 9
	maxQueryRows      = "99998"
)

// Cross-repo relations of one project, from the caller's side only. The tool stores each one in both projects;
// only the caller also has the local call edge to the same node. `a.start_line` is where the calling function
// starts (the tool records no line for the call itself).
const crossQuery = "MATCH (a)-[l:" + local + "]->(b)<-[r:" + cross + "]-(a) MATCH (p:Project) " +
	"RETURN DISTINCT type(r), p.name, a.file_path, a.start_line, r.target_project, r.target_file, " +
	"r.transport, r.url_path, r.channel_name"

type RawLink struct {
	Relation, FromProject, FromPath string
	FromLine                        int // 0 when unknown
	ToProject, ToPath, Route        string
}

func parseObject(stdout, command string) (map[string]any, error) {
	var value map[string]any
	if json.Unmarshal([]byte(stdout), &value) != nil || value == nil {
		// Never echoes the output.
		return nil, fmt.Errorf("unreadable output from %s %s", Name, command)
	}
	return value, nil
}

func cell(v any) string {
	switch t := v.(type) {
	case nil:
		return ""
	case float64:
		return strconv.FormatFloat(t, 'f', -1, 64)
	}
	return fmt.Sprint(v)
}

// ParseCrossLinks reads the output of the cross query asked with `--format json`.
func ParseCrossLinks(stdout string) ([]RawLink, error) {
	value, err := parseObject(stdout, "query_graph")
	if err != nil {
		return nil, err
	}
	unreadable := fmt.Errorf("unreadable output from %s query_graph", Name)
	rows, ok := value["rows"].([]any)
	if !ok {
		return nil, unreadable
	}
	links := []RawLink{}
	for _, raw := range rows {
		row, ok := raw.([]any)
		if !ok || len(row) != crossQueryColumns {
			return nil, unreadable
		}
		c := make([]string, crossQueryColumns)
		for i, v := range row {
			c[i] = cell(v)
		}
		line, err := strconv.Atoi(c[3])
		if err != nil || line < 0 {
			line = 0
		}
		route := c[7]
		if route == "" {
			route = c[8]
		}
		route = strings.TrimSpace(c[6] + " " + route)
		links = append(links, RawLink{c[0], c[1], c[2], line, c[4], c[5], shared.Redact(route)})
	}
	if value["has_more"] == true || value["truncated"] == true {
		return nil, fmt.Errorf("%s returned only part of the cross-repo links", Name)
	}
	return links, nil
}

func indexRepository(run Exec, dir, project string, mode ...string) (string, error) {
	return run(append([]string{"cli", "index_repository", "--repo-path", dir, "--name", project}, mode...))
}

func indexProject(run Exec, dir, project string) error {
	output, err := indexRepository(run, dir, project, "--mode", "fast")
	if err != nil {
		return err
	}
	value, err := parseObject(output, "index_repository")
	if err == nil && value["status"] != "indexed" {
		err = fmt.Errorf("%s did not index the repo", Name)
	}
	return err
}

func linkProject(run Exec, dir, project string, targets []string) error {
	mode := []string{"--mode", "cross-repo-intelligence"}
	for _, t := range targets {
		mode = append(mode, "--target-projects", t)
	}
	output, err := indexRepository(run, dir, project, mode...)
	if err != nil {
		return err
	}
	value, err := parseObject(output, "cross-repo pass")
	if err == nil && value["status"] != "success" {
		err = errors.New("the cross-repo pass did not succeed")
	}
	return err
}

func queryCrossLinks(run Exec, project string) ([]RawLink, error) {
	output, err := run([]string{"cli", "query_graph", "--project", project,
		"--query", crossQuery, "--format", "json", "--max-rows", maxQueryRows})
	if err != nil {
		return nil, err
	}
	return ParseCrossLinks(output)
}
