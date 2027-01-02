package cli_test

import (
	"os"
	"strings"
	"testing"

	"constellation/internal/model"
)

// upgrade runs the installer of the latest release for the coding agents that have the skill, and only when newer.
func TestUpgrade(t *testing.T) {
	s := loopSandbox(t)
	installer := func(version string) {
		s.write("release/install.sh", "#!/bin/sh\npinned="+version+"\necho \"$@\" >\"$HOME/ran\"\necho installing\n")
	}
	s.env = append(s.env, "CSTL_INSTALL_URL=file://"+s.abs("release/install.sh"))

	installer("v99.0.0")
	if got := decode[model.UpgradeResult](s, "upgrade", "--check"); !got.Newer || got.Latest != "99.0.0" || got.Status != "checked" {
		t.Errorf("check: %+v", got)
	}
	s.fails("no coding agent has the cstl skill", "upgrade")
	s.write(".claude/skills/cstl/SKILL.md", "x")
	s.write(".codex/skills/cstl/SKILL.md", "x")
	if got := decode[model.UpgradeResult](s, "upgrade"); got.Status != "upgraded" {
		t.Errorf("upgrade: %+v", got)
	}
	if got := s.read("ran"); got != "--for claude,codex\n" {
		t.Errorf("installer arguments: %q", got)
	}

	if err := os.Remove(s.abs("ran")); err != nil {
		t.Fatal(err)
	}
	installer("v" + model.Version)
	if got := decode[model.UpgradeResult](s, "upgrade"); got.Status != "current" || got.Newer {
		t.Errorf("same version: %+v", got)
	}
	if _, err := os.Stat(s.abs("ran")); err == nil {
		t.Error("ran the installer of the version already here")
	}
	installer("")
	s.fails("not the installer of a release", "upgrade")
}

// A newer agent replaces the copy cstl wrote, never one the user edited.
func TestAgentUpgrade(t *testing.T) {
	s := loopSandbox(t)
	install := []string{"install", "agent", "tester", "--for", "claude"}
	s.ok(install...)
	s.write("ctx/agents/tester.md", "---\nname: tester\ndescription: team's\n---\nnewer\n")
	if got := decode[model.InstallResult](s, install...); got.Status != "replaced" {
		t.Errorf("unedited copy: %+v", got)
	}
	matches := func(want string) {
		t.Helper()
		if got := s.read(".claude/agents/tester.md"); !strings.Contains(got, want) {
			t.Errorf("agent: %s", got)
		}
	}
	matches("newer")
	s.write(".claude/agents/tester.md", "mine")
	s.fails("exists and differs", install...)
	matches("mine")
}
