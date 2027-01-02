package model

import "slices"

// Environment is how the team's deployments are laid out, read from `environment.md`.
type Environment struct {
	// Levels are the team's own names, such as stability and cluster, from the widest.
	Levels []string `json:"levels"`
	// Targets is the places something can run, each with a value for some or all levels.
	Targets []map[string]string `json:"targets,omitempty"`
	// Source says where the full list lives. It has no commands: no app would own them.
	Source *Lookup `json:"source,omitempty"`
	// Body is the prose on how deployment works.
	Body string `json:"body,omitempty"`
}

// Selects says whether the target is one that where selects. A level that is not declared selects
// nothing, so that a typo never widens.
func (e Environment) Selects(where map[string][]string, target map[string]string) bool {
	for level, values := range where {
		if v, ok := target[level]; !ok || !slices.Contains(e.Levels, level) || !slices.Contains(values, v) {
			return false
		}
	}
	return true
}

// Places says whether a placement entry selects the target: by its where, and by no value of its
// except. A target without a level that except names is left out, so that a gap never widens.
func (e Environment) Places(entry PlacementTarget, target map[string]string) bool {
	for level, values := range entry.Except {
		if v, ok := target[level]; !ok || !slices.Contains(e.Levels, level) || slices.Contains(values, v) {
			return false
		}
		// A value that no target has is likely a typo, and would leave in what was meant to be out.
		for _, value := range values {
			if !slices.ContainsFunc(e.Targets, func(t map[string]string) bool { return t[level] == value }) {
				return false
			}
		}
	}
	return e.Selects(entry.Where, target)
}

type Lookup struct {
	Info any    `json:"info,omitempty"`
	Auth string `json:"auth,omitempty"`
}

// Placement is where an app runs: listed, looked up or nowhere. Only one of the three is set.
type Placement struct {
	Targets []PlacementTarget `json:"targets,omitempty"`
	Lookup  *Call             `json:"lookup,omitempty"`
	None    string            `json:"none,omitempty"`
	// By, Checked and Evidence say what backs the placement, as on a claim.
	By       string     `json:"by,omitempty"`
	Checked  string     `json:"checked,omitempty"`
	Evidence []Evidence `json:"evidence,omitempty"`
}

type PlacementTarget struct {
	// Where selects targets: every level named must have one of its values. Empty is every target.
	Where map[string][]string `json:"where"`
	// Except leaves out targets with one of these values.
	Except map[string][]string `json:"except,omitempty"`
	Info   any                 `json:"info,omitempty"`
	// Matched is the targets Where selects, filled in for an answer.
	Matched []map[string]string `json:"matched,omitempty"`
}

// EnvironmentAnswer is what `env` answers.
type EnvironmentAnswer struct {
	Found  bool   `json:"found"`
	Reason string `json:"reason,omitempty"`
	// File is where the environment is, or is to be, written.
	File string `json:"file"`
	*Environment
}
