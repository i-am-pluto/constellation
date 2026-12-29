// Package model holds the data types shared by stores, services and routes. It does no I/O.
package model

// Task is a task as the board shows it: always in a column.
type BoardTask struct {
	ID     string   `json:"id"`
	Title  string   `json:"title"`
	Status string   `json:"status"`
	Apps   []string `json:"apps"`
	Claim
	Body string `json:"body"`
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
	Apps   []string `json:"apps"`
	Claim
}

type TaskAnswer struct {
	Task BoardTask `json:"task"`
}

type ListAnswer struct {
	Statuses []string      `json:"statuses"`
	Tasks    []TaskSummary `json:"tasks"`
	Notes    []string      `json:"notes"`
}

type StatusChange struct {
	Statuses []BoardStatus `json:"statuses"`
	Moved    []string      `json:"moved,omitzero"`
}

type RoleUse struct {
	Name        string         `json:"name"`
	Description string         `json:"description,omitempty"`
	Skills      []LocatedEntry `json:"skills"`
	UsedBy      []string       `json:"used_by"`
	Agents      []LocatedEntry `json:"agents,omitempty"`
	Plugins     []LocatedEntry `json:"plugins,omitempty"`
}

type RoleList struct {
	Roles []RoleUse `json:"roles"`
}

type RoleChange struct {
	Roles []Role   `json:"roles"`
	Moved []string `json:"moved,omitzero"`
}
