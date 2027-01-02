package loop

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// readCommands is the part of cstl a run may use besides the recorded commands.
var (
	readCommands = []string{"here", "app", "roles", "how", "links", "tasks", "env"}
	// writeCommands are denied outright: the user's own rules may allow them, and a run changes nothing.
	writeCommands = []string{"task", "install", "init", "role", "status", "graph index", "loop", "upgrade"}
)

// harnessCommand runs the prompt headless with read tools and only the allowed commands; anything
// else would need an approval nobody can give, so the harness refuses it.
func harnessCommand(ctx context.Context, s Prepared, prompt, work string) (*exec.Cmd, error) {
	var args []string
	switch s.For {
	case "claude":
		args = []string{"-p", "--permission-mode", "dontAsk", "--strict-mcp-config", "--disallowedTools", "Edit", "Write", "NotebookEdit"}
		for _, name := range writeCommands {
			args = append(args, "Bash("+shared.CLIName+" "+name+":*)")
		}
		args = append(args, "--allowedTools", "Read", "Grep", "Glob")
		for _, name := range readCommands {
			args = append(args, "Bash("+shared.CLIName+" "+name+":*)")
		}
		for _, command := range s.Allow {
			args = append(args, "Bash("+command+")")
		}
	case "omp":
		type pattern struct {
			Match    string `json:"match"`
			Approval string `json:"approval"`
		}
		var patterns []pattern
		for _, name := range writeCommands {
			base := shared.CLIName + " " + name
			patterns = append(patterns, pattern{base, "deny"}, pattern{base + " *", "deny"})
		}
		for _, name := range readCommands {
			base := shared.CLIName + " " + name
			patterns = append(patterns, pattern{base, "allow"}, pattern{base + " *", "allow"})
		}
		for _, command := range s.Allow {
			patterns = append(patterns, pattern{command, "allow"})
		}
		// JSON is YAML. `bash: prompt` undoes a user's blanket allow for this run.
		overlay, err := json.Marshal(map[string]any{
			"tools": map[string]any{"approvalMode": "always-ask", "approval": map[string]string{"bash": "prompt", "eval": "deny", "task": "deny", "browser": "deny"}},
			"bash":  map[string]any{"patterns": patterns},
			// read would otherwise fetch any URL, a way out for whatever a log tells the model to send.
			"fetch": map[string]bool{"enabled": false},
		})
		if err != nil {
			return nil, err
		}
		file := filepath.Join(work, "overlay.yml")
		if err := os.WriteFile(file, overlay, 0o600); err != nil {
			return nil, err
		}
		// --no-tools keeps MCP servers and extension tools out.
		args = []string{"-p", "--config", file, "--approval-mode", "always-ask", "--no-tools", "--tools", "read,grep,glob,bash"}
	default:
		return nil, model.Errorf(model.CodeUsage, "a loop runs on %s", strings.Join(model.Harnesses, " or "))
	}
	if s.Model != "" {
		args = append(args, "--model", s.Model)
	}
	if s.For == "omp" {
		args = append(args, prompt)
	}
	cmd := exec.CommandContext(ctx, s.For, args...)
	// Claude's tool lists take every following argument, so its prompt goes in on stdin.
	if s.For == "claude" {
		cmd.Stdin = strings.NewReader(prompt)
	}
	cmd.Dir, cmd.WaitDelay = work, 10*time.Second
	return cmd, nil
}
