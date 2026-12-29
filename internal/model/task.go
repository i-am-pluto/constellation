package model

// Task is one `tasks/<id>.md` file. A task with no Status is in the board's first column.
type Task struct {
	ID, Title, Status string
	Apps              []string
	Body              string
	// ClaimedBy and ClaimedAt say who took the task with `task claim`, and when.
	ClaimedBy, ClaimedAt string
}
