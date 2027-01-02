package routes

import (
	"errors"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/service/query"
	"constellation/internal/service/workspace"
)

// errReported fails the command after its answer, which already says what is wrong, was printed.
var ErrReported = errors.New("reported")

func parseChoice(value, what string, allowed []string) (string, error) {
	if !slices.Contains(allowed, value) {
		return "", model.Errorf(model.CodeUsage, "%s must be one of %s", what, strings.Join(allowed, ", "))
	}
	return value, nil
}

func requireContextDir(f Flags) (string, error) { return workspace.Dir(f.value("context")) }

// withFreshIndex runs work against an up to date index of the chosen context repo.
func withFreshIndex(f Flags, work func(*query.Index) error) error {
	dir, err := requireContextDir(f)
	if err != nil {
		return err
	}
	return query.WithFresh(dir, work)
}

// answer prints what query finds in an up to date index.
func answer[T any](f Flags, ask func(*query.Index) (T, error)) error {
	var out T
	if err := withFreshIndex(f, func(x *query.Index) (err error) {
		out, err = ask(x)
		return err
	}); err != nil {
		return err
	}
	return printJSON(out)
}

var contextOnly = []string{"context"}

// commandList is in the order help shows them. A two-word name is a subcommand.
func CommandList() []Command {
	return slices.Concat(questionCommands(), taskCommands(), statusCommands(), roleCommands(), itemCommands(), loopCommands(), upkeepCommands(), upgradeCommands(), learnCommands(), verifyCommands())
}
