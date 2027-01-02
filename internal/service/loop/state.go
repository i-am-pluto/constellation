package loop

import (
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// Prepared is what a run needs, as agreed when the loop was scheduled. Runs use this copy, so a later
// change in the shared context repo cannot widen what runs unattended.
type Prepared struct {
	Loop    string   `json:"loop"`
	App     string   `json:"app"`
	Context string   `json:"context"`
	For     string   `json:"for"`
	Model   string   `json:"model,omitempty"`
	Every   string   `json:"every"`
	Prompt  string   `json:"prompt"`
	Allow   []string `json:"allow,omitempty"`
	Notify  string   `json:"notify,omitempty"`
	// Outdated says the recorded commands or the loop changed since this was saved.
	Outdated bool `json:"-"`
}

// stateDir holds this user's schedules and reports.
func stateDir() string {
	if dir := os.Getenv("XDG_STATE_HOME"); filepath.IsAbs(dir) {
		return filepath.Join(dir, shared.CLIName)
	}
	return filepath.Join(shared.HomeDir(), ".local", "state", shared.CLIName)
}

// loopDir is where one loop of one app keeps its schedule and reports. Both names match
// model.NamePattern, so neither leaves the directory.
func loopDir(app, loop string) string { return filepath.Join(stateDir(), "loops", app, loop) }

const (
	scheduleFile = "schedule.json"
	latestFile   = "latest.md"
)

// readSchedule is nil when the loop is not scheduled for the app.
func readSchedule(app, loop string) (*Prepared, error) {
	file := filepath.Join(loopDir(app, loop), scheduleFile)
	text, err := os.ReadFile(file)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var s Prepared
	if err := json.Unmarshal(text, &s); err != nil {
		return nil, model.Errorf(model.CodeInvalidFile, "%s: %v; schedule the loop again", file, err)
	}
	return &s, nil
}

func writeSchedule(s Prepared) error {
	dir := loopDir(s.App, s.Loop)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	text, err := json.MarshalIndent(s, "", "  ")
	if err != nil {
		return err
	}
	return shared.WriteFileAtomically(filepath.Join(dir, scheduleFile), string(text)+"\n")
}

// latestReport is the last successful report, "" when there is none.
func latestReport(app, loop string) string {
	file := filepath.Join(loopDir(app, loop), latestFile)
	if _, err := os.Stat(file); err != nil {
		return ""
	}
	return file
}
