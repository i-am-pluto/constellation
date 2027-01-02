package routes

import (
	"os"

	"constellation/internal/model"
	"constellation/internal/service/upgrade"
	"constellation/internal/shared"
)

func upgradeCommands() []Command {
	return []Command{{Name: "upgrade", Group: "Setup", synopsis: "[--check] [--force]",
		Summary: "install the latest release over this one, for the coding agents that have the skill",
		flags:   []string{"check", "force"}, Run: upgradeCommand}}
}

func upgradeCommand(_ []string, f Flags) error {
	latest, script, err := upgrade.Latest()
	if err != nil {
		return err
	}
	result := model.UpgradeResult{Current: model.Version, Latest: latest, Newer: upgrade.Newer(latest, model.Version),
		For: upgrade.Installed()}
	switch {
	case f.Has("check"):
		result.Status = "checked"
	case !result.Newer && !f.Has("force"):
		result.Status = "current"
	case len(result.For) == 0:
		return model.Errorf(model.CodeNotFound, "no coding agent has the %s skill; run the install command in the README", shared.CLIName)
	default:
		// stdout stays the answer.
		if err := upgrade.Run(script, result.For, os.Stderr); err != nil {
			return err
		}
		result.Status = "upgraded"
	}
	return printJSON(result)
}
