package model

// ScanSources are the histories `learn scan` can read: agent session logs and the shell's.
var ScanSources = []string{"claude", "codex", "omp", "pi", "shell"}

// SourceShell is the one source whose files are plain lines rather than JSON transcripts.
const SourceShell = "shell"

// ScanRequest narrows what `learn scan` reads, as the histories are private.
type ScanRequest struct {
	// Sources are among ScanSources; none means all.
	Sources []string
	// Match keeps only the commands that contain it.
	Match string
	// Repos keeps the session commands run in them; shell history names no repo and is not filtered.
	Repos []string
	// Since, as YYYY-MM-DD, leaves out what ran before it or has no date.
	Since string
}

// ScanCommand is a command found in past work; how often and where tells whether it is worth recording.
type ScanCommand struct {
	Command string   `json:"command"`
	Count   int      `json:"count"`
	Sources []string `json:"sources"`
	// Repos are where sessions ran it, as ~/… paths, and Last the latest day it ran.
	Repos []string `json:"repos,omitempty"`
	Last  string   `json:"last,omitempty"`
}

// RepoActivity says that a repo has commands to scan, without showing them.
type RepoActivity struct {
	Repo     string `json:"repo"`
	Commands int    `json:"commands"`
	Last     string `json:"last,omitempty"`
}

// ReposAnswer lists the repos, most commands first.
type ReposAnswer struct {
	Repos        []RepoActivity `json:"repos"`
	Dropped      int            `json:"dropped"`
	SkippedLines int            `json:"skipped_lines"`
	Unrecognized []string       `json:"unrecognized,omitempty"`
}

// ScanAnswer also says what is missing from it, so an agent does not take it for the whole history.
type ScanAnswer struct {
	Commands []ScanCommand `json:"commands"`
	// Dropped counts the commands left out because they seem to carry a secret.
	Dropped int `json:"dropped"`
	// SkippedLines counts transcript lines that were too long or not valid JSON.
	SkippedLines int  `json:"skipped_lines"`
	Truncated    bool `json:"truncated"`
	// Unrecognized are the sources with transcripts in which no tool call was found: their format may
	// have changed.
	Unrecognized []string `json:"unrecognized,omitempty"`
}
