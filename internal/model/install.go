package model

type InstallRequest struct {
	ContextDir, Kind, Name, Harness string
	DryRun, Force                   bool
}

// Result is what was done. A dry run of a folder shows what would be written, what of it can run,
// and what would be lost.
type InstallResult struct {
	Context    string   `json:"context"`
	Kind       string   `json:"kind"`
	Name       string   `json:"name"`
	For        string   `json:"for"`
	DryRun     bool     `json:"dry_run,omitempty"`
	Files      []string `json:"files,omitempty"`
	Executable []string `json:"executable,omitempty"`
	Removes    []string `json:"removes,omitempty"`
	Target     string   `json:"target,omitempty"`
	Command    []string `json:"command,omitempty"`
	Status     string   `json:"status"`
	Note       string   `json:"note,omitempty"`
}
