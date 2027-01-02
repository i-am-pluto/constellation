// Package model holds the data types shared by stores, services and routes. It does no I/O.
package model

// Task is a task as the board shows it: always in a column.
type BoardTask struct {
	ID     string   `json:"id"`
	Title  string   `json:"title"`
	Status string   `json:"status"`
	Apps   []string `json:"apps,omitempty"`
	Claim
	Body string `json:"body,omitempty"`
}

// Claim is who is working on a task; absent when nobody said.
type Claim struct {
	ClaimedBy string `json:"claimed_by,omitempty"`
	ClaimedAt string `json:"claimed_at,omitempty"`
}

type TaskSummary struct {
	ID     string   `json:"id"`
	Title  string   `json:"title"`
	Status string   `json:"status"`
	Apps   []string `json:"apps,omitempty"`
	Claim
}

type TaskAnswer struct {
	Task BoardTask `json:"task"`
}

type ListAnswer struct {
	Columns  []string      `json:"columns"`
	Tasks    []TaskSummary `json:"tasks"`
	Warnings []string      `json:"warnings,omitempty"`
}

type StatusChange struct {
	Statuses     []BoardStatus `json:"statuses"`
	ChangedTasks []string      `json:"changed_tasks,omitempty"`
}

type RoleUse struct {
	Name        string         `json:"name"`
	Description string         `json:"description,omitempty"`
	Expected    bool           `json:"expected,omitempty"`
	Skills      []LocatedEntry `json:"skills,omitempty"`
	UsedBy      []string       `json:"used_by,omitempty"`
	Agents      []LocatedEntry `json:"agents,omitempty"`
	Plugins     []LocatedEntry `json:"plugins,omitempty"`
}

type RoleList struct {
	Roles []RoleUse `json:"roles"`
}

type RoleChange struct {
	Roles       []Role   `json:"roles"`
	ChangedApps []string `json:"changed_apps,omitempty"`
}
