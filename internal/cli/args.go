package cli

import (
	"fmt"
	"strings"
)

type option struct{ text bool }

var options = map[string]option{
	"context": {text: true}, "force": {}, "direction": {text: true}, "out": {text: true}, "container": {text: true},
	"input": {text: true}, "status": {text: true}, "app": {text: true}, "body": {text: true},
	"note": {text: true}, "description": {text: true}, "do": {text: true}, "when": {text: true}, "before": {text: true},
	"closed": {}, "open": {}, "to": {text: true}, "type": {text: true}, "for": {text: true}, "dry-run": {}, "help": {},
}

// flags is what was given on the command line; a boolean flag is present with an empty value.
type flags struct {
	values map[string][]string
	order  []string
}

func (f flags) has(name string) bool { _, ok := f.values[name]; return ok }

// value is the last one given, "" when the flag was not.
func (f flags) value(name string) string {
	if v := f.values[name]; len(v) > 0 {
		return v[len(v)-1]
	}
	return ""
}

// optional is nil when the flag was not given.
func (f flags) optional(name string) *string {
	if !f.has(name) {
		return nil
	}
	v := f.value(name)
	return &v
}

func parseCommandLine(argv []string) (words []string, f flags, err error) {
	f.values = map[string][]string{}
	for i := 0; i < len(argv); i++ {
		arg := argv[i]
		switch {
		case arg == "--":
			return append(words, argv[i+1:]...), f, nil
		case arg == "-h":
			f.set("help", "")
		case strings.HasPrefix(arg, "--"):
			used, err := f.parseLong(argv[i:])
			if err != nil {
				return nil, f, err
			}
			i += used - 1
		case len(arg) > 1 && arg[0] == '-':
			return nil, f, fmt.Errorf("unknown option '%s'", arg)
		default:
			words = append(words, arg)
		}
	}
	return words, f, nil
}

func (f *flags) set(name, value string) {
	if !f.has(name) {
		f.order = append(f.order, name)
	}
	f.values[name] = append(f.values[name], value)
}

// parseLong reads `--name`, `--name=value` or `--name value`, and says how many arguments it used.
func (f *flags) parseLong(argv []string) (int, error) {
	name, value, inline := strings.Cut(argv[0][2:], "=")
	o, known := options[name]
	used := 1
	switch {
	case !known:
		return 0, fmt.Errorf("unknown option '--%s'", name)
	case !o.text && inline:
		return 0, fmt.Errorf("option '--%s' does not take an argument", name)
	case o.text && !inline:
		if len(argv) < 2 || (len(argv[1]) > 1 && argv[1][0] == '-') {
			return 0, fmt.Errorf("option '--%s <value>' argument missing", name)
		}
		value, used = argv[1], 2
	}
	f.set(name, value)
	return used, nil
}
