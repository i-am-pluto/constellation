package repo

import (
	"constellation/internal/model"
)

// listing is what one file lists.
type listing struct {
	file  string
	lists []model.Attachments
}

type loader struct {
	dir string
	ctx model.Context
	// hasWorkspace is false when workspace.yml is broken: its lists then say nothing.
	hasWorkspace bool
}

// Readers for untrusted YAML values. Messages name the field and never echo its value: it may be a secret.
// They panic with a parseError, which `catch` turns back into an error at each entry point.

type parseError struct{ err error }

type converter struct{ aliases int }
