package model

import "fmt"

// Error codes; the command line turns each into an exit code.
const (
	CodeUsage       = "usage"
	CodeNotFound    = "not_found"
	CodeConflict    = "conflict"
	CodeBusy        = "busy"
	CodeUnavailable = "unavailable"
	// CodeInvalidFile is a file that must be fixed before the command can run.
	CodeInvalidFile = "invalid_file"
	CodeInternal    = "internal"
)

// Error is what a command that failed answers on stderr.
type Error struct {
	Code    string `json:"code"`
	Message string `json:"message"`
	// Retryable says the same command may work if asked again.
	Retryable   bool     `json:"retryable"`
	Suggestions []string `json:"suggestions,omitempty"`
}

func (e *Error) Error() string { return e.Message }

// Errorf is an error of one code.
func Errorf(code, format string, args ...any) *Error {
	return &Error{Code: code, Message: fmt.Sprintf(format, args...)}
}
