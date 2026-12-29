package codegraph

import (
	"bytes"
)

// Exec runs the pinned binary with these arguments and returns its stdout.
type Exec func(args []string) (string, error)

type capped struct {
	bytes.Buffer
	overflow func()
}
