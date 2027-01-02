package model

// VerifyCommand is a recorded read-only command, and whether `verify run` would take it, so an agent
// does not ask for approval of one that cannot run.
type VerifyCommand struct {
	Command string `json:"command"`
	// Role is set for a connection's command and To for a link's.
	Role string `json:"role,omitempty"`
	To   string `json:"to,omitempty"`
	// For is "placement" for a command that looks up where the app runs.
	For string `json:"for,omitempty"`
	// Template is the recorded entry this command was filled in from.
	Template string `json:"template,omitempty"`
	Runnable bool   `json:"runnable"`
	Why      string `json:"why,omitempty"`
	// Run is the `verify run` line to paste into a shell as it is: the record may hold what a shell would
	// expand if the agent quoted it itself.
	Run string `json:"run,omitempty"`
}

// VerifyList is what `verify <app>` answers.
type VerifyList struct {
	App      string          `json:"app"`
	Commands []VerifyCommand `json:"commands"`
	Warnings []string        `json:"warnings,omitempty"`
}

// VerifyRun is what one run showed; the agent, not cstl, judges whether the record still holds.
type VerifyRun struct {
	App     string `json:"app"`
	Command string `json:"command"`
	// ExitCode is -1 when the command was killed.
	ExitCode   int   `json:"exit_code"`
	OK         bool  `json:"ok"`
	DurationMS int64 `json:"duration_ms"`
	// Output is the end of stdout and stderr together.
	Output    string `json:"output"`
	Truncated bool   `json:"truncated"`
	TimedOut  bool   `json:"timed_out"`
}
