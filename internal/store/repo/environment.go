package repo

import (
	"errors"
	"io/fs"
	"regexp"
	"slices"

	"constellation/internal/model"
)

var levelName = regexp.MustCompile(`^[a-z][a-z0-9_-]*$`)

// ReadEnvironment is nil when the context repo has no environment.md. It is read when needed, not indexed.
func ReadEnvironment(contextDir string) (*model.Environment, error) {
	text, err := ReadStored(contextDir, model.EnvironmentFile)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	env, err := ParseEnvironment(string(text))
	if err != nil {
		return nil, err
	}
	return &env, nil
}

// ParseEnvironment reads `environment.md`.
func ParseEnvironment(text string) (env model.Environment, err error) {
	defer catch(&err)
	data, present, body, err := frontmatter(text)
	check(err)
	if !present {
		fail("frontmatter", "is required, between two --- lines")
	}
	raw := readMap(data, "frontmatter")
	env.Body = body
	env.Levels = readList(raw["levels"], "levels", readString)
	if len(env.Levels) == 0 {
		fail("levels", "needs at least one level")
	}
	for i, level := range env.Levels {
		// `<window>` in a command is the time range of a loop.
		if !levelName.MatchString(level) || level == "window" || slices.Contains(env.Levels[:i], level) {
			fail("levels", "must be distinct names matching "+levelName.String()+", and not \"window\"")
		}
	}
	env.Targets = readList(raw["targets"], "targets", func(value any, field string) map[string]string {
		target := map[string]string{}
		for level, v := range readMap(value, field) {
			target[level] = readText(v, field+"."+level)
		}
		return target
	})
	if v := raw["source"]; v != nil {
		call := parseCall(readMap(v, "source"), "source.")
		env.Source = &model.Lookup{Info: call.Info, Auth: call.Auth}
	}
	return env, nil
}

// readText refuses a number or a boolean: writing it back as text could change it, as 1.10 to 1.1.
func readText(value any, field string) string {
	if s, ok := value.(string); ok && s != "" {
		return s
	}
	fail(field, "must be text; quote it")
	return ""
}

func parsePlacement(value any) *model.Placement {
	if value == nil {
		return nil
	}
	raw := readMap(value, "placement")
	set := 0
	for _, key := range []string{"targets", "lookup", "none"} {
		if raw[key] != nil {
			set++
		}
	}
	if set != 1 {
		fail("placement", "needs exactly one of targets, lookup and none")
	}
	p := &model.Placement{}
	optional(raw, "none", "placement.", readString, &p.None)
	if v := raw["lookup"]; v != nil {
		call := parseCall(readMap(v, "placement.lookup"), "placement.lookup.")
		p.Lookup = &call
	}
	origin := parseOrigin(raw, "placement.")
	if raw["by"] != nil {
		p.By = origin.By
	}
	p.Checked, p.Evidence = origin.Checked, origin.Evidence
	if raw["targets"] != nil {
		p.Targets = readList(raw["targets"], "placement.targets", parsePlacementTarget)
		if len(p.Targets) == 0 {
			fail("placement.targets", "needs at least one entry")
		}
	}
	return p
}

func parsePlacementTarget(value any, field string) model.PlacementTarget {
	raw := readMap(value, field)
	if raw["where"] == nil {
		fail(field+".where", "is required; {} is every target")
	}
	target := model.PlacementTarget{Where: parseWhere(raw["where"], field+".where")}
	if v, present := raw["except"]; present {
		target.Except = parseWhere(v, field+".except")
	}
	if v := raw["info"]; v != nil {
		target.Info = parseCall(map[string]any{"info": v}, field+".").Info
	}
	return target
}

// parseWhere reads the values of levels that select targets.
func parseWhere(value any, field string) map[string][]string {
	out := map[string][]string{}
	for level, v := range readMap(value, field) {
		at := field + "." + level
		values := readList(v, at, readText)
		if len(values) == 0 {
			fail(at, "needs at least one value")
		}
		out[level] = values
	}
	return out
}
