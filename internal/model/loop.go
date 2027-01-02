package model

// LoopsDir holds the context repo's own loops.
const LoopsDir = "loops"

// Loop is a prompt run again and again against one app.
type Loop struct {
	Name        string `json:"name"`
	Description string `json:"description,omitempty"`
	// Every is the default interval, such as 1d.
	Every string `json:"every,omitempty"`
	// Source is "cstl" for a bundled loop, else the file.
	Source string `json:"source,omitempty"`
	Body   string `json:"-"`
	Error  string `json:"error,omitempty"`
	// Scheduled is where this user runs it.
	Scheduled []LoopSchedule `json:"scheduled,omitempty"`
}

// LoopSchedule is one loop scheduled for one app.
type LoopSchedule struct {
	App   string `json:"app"`
	For   string `json:"for"`
	Every string `json:"every"`
	// Outdated says the prompt or the commands changed since it was scheduled.
	Outdated   bool   `json:"outdated,omitempty"`
	LastReport string `json:"last_report,omitempty"`
}

// LoopRequest is what the command line says about a loop; empty means not said.
type LoopRequest struct {
	ContextDir, Loop, App, Harness, Model, Every, At, Notify string
	DryRun                                                   bool
}

// SkippedCommand is a recorded command a loop may not run.
type SkippedCommand struct {
	Command string `json:"command"`
	Why     string `json:"why"`
}

// LoopPlan is what an unattended run gets: the prompt and the only commands it may run.
type LoopPlan struct {
	Prompt string
	Allow  []string
	// Skipped are recorded but not allowed; Blind are health roles with no command to read them.
	Skipped []SkippedCommand
	Blind   []string
}

// LoopResult answers schedule and unschedule.
type LoopResult struct {
	Loop    string           `json:"loop"`
	App     string           `json:"app"`
	For     string           `json:"for,omitempty"`
	Cron    string           `json:"cron,omitempty"`
	Allow   []string         `json:"allow,omitempty"`
	Skipped []SkippedCommand `json:"skipped,omitempty"`
	Blind   []string         `json:"blind,omitempty"`
	Reports string           `json:"reports,omitempty"`
	Status  string           `json:"status"`
}

// LoopRun answers run.
type LoopRun struct {
	Loop    string `json:"loop"`
	App     string `json:"app"`
	Report  string `json:"report"`
	Summary string `json:"summary,omitempty"`
	Status  string `json:"status"`
	Note    string `json:"note,omitempty"`
}
