// Package routes is the entry point of every command: it reads the arguments and calls a service.
package routes

import (
	"slices"

	"constellation/internal/model"
	"constellation/internal/shared"
)

func (c Command) Signature() string {
	if c.synopsis == "" {
		return c.Name
	}
	return c.Name + " " + c.synopsis
}

func (c Command) Usage() string {
	return "usage: " + shared.CLIName + " " + c.Signature() + "\n  " + c.Summary
}

func (c Command) Validate(args []string, f Flags) error {
	for _, name := range f.order {
		if !slices.Contains(c.flags, name) {
			return model.Errorf(model.CodeUsage, "%s %s does not take --%s\n%s", shared.CLIName, c.Name, name, c.Usage())
		}
	}
	if len(args) < c.min || (c.max >= 0 && len(args) > c.max) {
		return model.Errorf(model.CodeUsage, "wrong number of arguments\n%s", c.Usage())
	}
	return nil
}
