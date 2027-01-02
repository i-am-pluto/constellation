package routes

import (
	"strings"

	"constellation/internal/model"
)

var options = map[string]option{
	"context": {text: true}, "force": {}, "direction": {text: true},
	"status": {text: true}, "app": {text: true}, "body": {text: true},
	"note": {text: true}, "as": {text: true}, "from": {text: true}, "description": {text: true}, "do": {text: true}, "when": {text: true}, "before": {text: true},
	"match": {text: true}, "repo": {text: true}, "since": {text: true}, "closed": {}, "open": {}, "to": {text: true}, "type": {text: true}, "for": {text: true}, "format": {text: true}, "dry-run": {}, "every": {text: true}, "at": {text: true}, "notify": {text: true}, "model": {text: true}, "scheduled": {}, "check": {}, "help": {}, "full": {}, "on": {text: true},
}

func (f Flags) Has(name string) bool { _, ok := f.Values[name]; return ok }

// value is the last one given, "" when the flag was not.
func (f Flags) value(name string) string {
	if v := f.Values[name]; len(v) > 0 {
		return v[len(v)-1]
	}
	return ""
}

// optional is nil when the flag was not given.
func (f Flags) optional(name string) *string {
	if !f.Has(name) {
		return nil
	}
	v := f.value(name)
	return &v
}

func (f *Flags) Set(name, value string) {
	if !f.Has(name) {
		f.order = append(f.order, name)
	}
	f.Values[name] = append(f.Values[name], value)
}

// parseLong reads `--name`, `--name=value` or `--name value`, and says how many arguments it used.
func (f *Flags) ParseLong(argv []string) (int, error) {
	name, value, inline := strings.Cut(argv[0][2:], "=")
	o, known := options[name]
	used := 1
	switch {
	case !known:
		return 0, model.Errorf(model.CodeUsage, "unknown option '--%s'", name)
	case !o.text && inline:
		return 0, model.Errorf(model.CodeUsage, "option '--%s' does not take an argument", name)
	case o.text && !inline:
		// The next argument is the value whatever it starts with, such as `- [ ] a` or `-x`.
		if len(argv) < 2 {
			return 0, model.Errorf(model.CodeUsage, "option '--%s <value>' argument missing", name)
		}
		value, used = argv[1], 2
	}
	f.Set(name, value)
	return used, nil
}
