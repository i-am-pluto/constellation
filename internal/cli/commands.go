package cli

// One entry per command: how it is called, what it takes and what it does. The help text is built from these.

import (
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"

	"constellation/internal/index"
	"constellation/internal/repo"
	"constellation/internal/shared"
)

type command struct {
	name, group string
	// synopsis is the arguments and flags after the command name, as shown in help.
	synopsis, summary string
	// How many positional arguments it takes; max -1 is any number.
	min, max int
	// The flags it reads; any other is an error, so none is silently ignored.
	flags []string
	run   func(args []string, f flags) error
}

// errReported fails the command after its answer, which already says what is wrong, was printed.
var errReported = errors.New("reported")

func parseChoice(value, what string, allowed []string) (string, error) {
	if !slices.Contains(allowed, value) {
		return "", fmt.Errorf("%s must be one of %s", what, strings.Join(allowed, ", "))
	}
	return value, nil
}

func requireContextDir(f flags) (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}
	dir := repo.ResolveContextDir(f.value("context"), cwd)
	if dir == "" {
		return "", fmt.Errorf("No context repo. Run: %s init <dir>", shared.CLIName)
	}
	return dir, nil
}

// withFreshIndex runs work against an up to date index and closes it afterwards.
func withFreshIndex(f flags, work func(*index.Index) error) (err error) {
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	if !repo.HasWorkspaceFile(dir) {
		return fmt.Errorf("no %s in %s", repo.WorkspaceFile, dir)
	}
	// SQLite's own messages ("file is not a database") do not say which file.
	named := func(err error) error {
		if err != nil && index.IsSQLiteError(err) {
			file, _ := repo.DatabasePath(dir)
			return fmt.Errorf("index %s: %w", file, err)
		}
		return err
	}
	x, err := index.Open(dir)
	if err != nil {
		return named(err)
	}
	defer func() { err = errors.Join(err, x.Close()) }()
	if err := x.ReindexIfStale(); err != nil {
		return named(err)
	}
	return named(work(x))
}

// answer prints what query finds in an up to date index.
func answer[T any](f flags, query func(*index.Index) (T, error)) error {
	var out T
	if err := withFreshIndex(f, func(x *index.Index) (err error) {
		out, err = query(x)
		return err
	}); err != nil {
		return err
	}
	return printJSON(out)
}

var contextOnly = []string{"context"}

// commandList is in the order help shows them. A two-word name is a subcommand.
func commandList() []command {
	return slices.Concat(questionCommands(), taskCommands(), statusCommands(), roleCommands(), itemCommands(), upkeepCommands())
}
