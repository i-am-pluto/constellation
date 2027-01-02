package history

import (
	"bytes"
	"encoding/json"
	"errors"
	"path"
	"path/filepath"
	"slices"
	"strings"
)

// Call is one command a tool call ran or tried. Dir and Time (RFC 3339) are "" when not recorded.
// Wrapper is what ran the shell whose script Command is, such as `env A=1`: to be checked for secrets.
type Call struct{ ID, Command, Wrapper, Dir, Time string }

// Session reads the lines of one transcript; it carries the directory that header lines name.
type Session struct{ dir string }

// The formats, by what marks a line of a call and of a header.
var (
	callMarkers   = []string{`"tool_use"`, `"toolCall"`, `function_call"`, `"custom_tool_call"`, `"local_shell_call"`}
	headerMarkers = []string{`"session"`, `"session_meta"`, `"turn_context"`}
	shellTools    = []string{"Bash", "bash", "shell", "shell_command", "exec_command", "container.exec"}
	shells        = []string{"sh", "bash", "zsh"}
	wrappers      = []string{"sudo", "env", "timeout", "time", "nohup"}
)

// record is the parts of a line of any of the formats that tell of a call.
type record struct {
	Type      string `json:"type"`
	Cwd       string `json:"cwd"`
	Timestamp string `json:"timestamp"`
	Message   struct {
		Content json.RawMessage `json:"content"`
	} `json:"message"`
	// Payload is Codex's.
	Payload struct {
		block
		Cwd    string `json:"cwd"`
		CallID string `json:"call_id"`
		Action struct {
			Command          json.RawMessage `json:"command"`
			WorkingDirectory string          `json:"working_directory"`
		} `json:"action"`
	} `json:"payload"`
}

// block is a tool call: Claude puts the arguments in input, the others in arguments.
type block struct {
	Type      string          `json:"type"`
	ID        string          `json:"id"`
	Name      string          `json:"name"`
	Input     json.RawMessage `json:"input"`
	Arguments json.RawMessage `json:"arguments"`
}

type arguments struct {
	Command json.RawMessage `json:"command"`
	Cmd     string          `json:"cmd"`
	Workdir string          `json:"workdir"`
	Cwd     string          `json:"cwd"`
}

// Marks says whether the line may hold a call or a header, without decoding it.
func Marks(line []byte) (call, header bool) {
	has := func(marker string) bool { return bytes.Contains(line, []byte(marker)) }
	return slices.ContainsFunc(callMarkers, has), slices.ContainsFunc(headerMarkers, has)
}

// Calls are the shell commands that the tool calls of a line ran; ok is false for broken JSON.
func (s *Session) Calls(line []byte) (calls []Call, ok bool) {
	var r record
	// A field of another type than expected leaves the rest readable.
	var syntax *json.SyntaxError
	if err := json.Unmarshal(line, &r); errors.As(err, &syntax) {
		return nil, false
	}
	add := func(id, dir string, command json.RawMessage) {
		if text, wrapper := commandText(command); text != "" {
			switch {
			case dir == "":
				dir = s.dir
			case !filepath.IsAbs(dir) && s.dir != "":
				dir = filepath.Join(s.dir, dir)
			}
			calls = append(calls, Call{ID: id, Command: text, Wrapper: wrapper, Dir: dir, Time: r.Timestamp})
		}
	}
	run := func(b block, id string) {
		if !slices.Contains(shellTools, b.Name) {
			return
		}
		raw := b.Arguments
		if raw == nil {
			raw = b.Input
		}
		var a arguments
		// Codex writes the arguments as JSON inside a string, and a custom call's input is the script.
		var text string
		if json.Unmarshal(raw, &text) == nil {
			if json.Unmarshal([]byte(text), &a) != nil {
				a.Command = raw
			}
		} else if json.Unmarshal(raw, &a) != nil {
			return
		}
		if a.Command == nil && a.Cmd != "" {
			a.Command, _ = json.Marshal(a.Cmd)
		}
		dir := a.Workdir
		if dir == "" {
			dir = a.Cwd
		}
		add(id, dir, a.Command)
	}
	switch r.Type {
	case "session":
		s.dir = r.Cwd
	case "session_meta", "turn_context":
		if r.Payload.Cwd != "" {
			s.dir = r.Payload.Cwd
		}
	}
	// Claude names the directory on each line.
	if r.Type != "session" && r.Cwd != "" {
		s.dir = r.Cwd
	}
	switch p := r.Payload; p.Type {
	case "function_call", "custom_tool_call":
		run(p.block, p.CallID)
	case "local_shell_call":
		add(p.CallID, p.Action.WorkingDirectory, p.Action.Command)
	}
	var blocks []block
	if json.Unmarshal(r.Message.Content, &blocks) == nil {
		for _, b := range blocks {
			if b.Type == "tool_use" || b.Type == "toolCall" {
				run(b, b.ID)
			}
		}
	}
	return calls, true
}

// commandText is a command given as a string or as a program with its arguments. Of `bash -lc <script>`,
// also behind `timeout` or `env`, it is the script.
func commandText(raw json.RawMessage) (command, wrapper string) {
	var text string
	if json.Unmarshal(raw, &text) == nil {
		return text, ""
	}
	var argv []string
	if json.Unmarshal(raw, &argv) != nil {
		return "", ""
	}
	at, script := shellScript(argv)
	for i, argument := range argv {
		argv[i] = quote(argument)
	}
	if script != "" {
		return script, strings.Join(argv[:at], " ")
	}
	return strings.Join(argv, " "), ""
}

// shellScript finds the script a shell is given, and where the shell is. Only wrappers, their options
// and assignments may precede it: in `ssh h bash -c x` the script runs elsewhere.
func shellScript(argv []string) (at int, script string) {
	for i, argument := range argv {
		if slices.Contains(shells, path.Base(argument)) {
			for j := i + 1; j+1 < len(argv) && strings.HasPrefix(argv[j], "-"); j++ {
				if !strings.HasPrefix(argv[j], "--") && strings.HasSuffix(argv[j], "c") {
					return i, argv[j+1]
				}
			}
			return 0, ""
		}
		wraps := slices.Contains(wrappers, path.Base(argument)) ||
			i > 0 && (strings.HasPrefix(argument, "-") || strings.Contains(argument, "=") || strings.Trim(argument, "0123456789.smhd") == "")
		if !wraps {
			break
		}
	}
	return 0, ""
}

// quote is the argument as a shell would need it written.
func quote(argument string) string {
	plain := func(r rune) bool {
		return r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' || strings.ContainsRune("_@%+=:,./-", r)
	}
	if argument != "" && strings.IndexFunc(argument, func(r rune) bool { return !plain(r) }) < 0 {
		return argument
	}
	return "'" + strings.ReplaceAll(argument, "'", `'\''`) + "'"
}
