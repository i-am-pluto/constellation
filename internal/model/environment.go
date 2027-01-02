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

type Lookup struct {
	Info any    `json:"info,omitempty"`
	Auth string `json:"auth,omitempty"`
}

// Placement is where an app runs: listed, looked up or nowhere. Only one of the three is set.
type Placement struct {
	Targets []PlacementTarget `json:"targets,omitempty"`
	Lookup  *Call             `json:"lookup,omitempty"`
	None    string            `json:"none,omitempty"`
}

type PlacementTarget struct {
	// Where selects targets: every level named must have one of its values. Empty is every target.
	Where map[string][]string `json:"where"`
	Info  any                 `json:"info,omitempty"`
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
