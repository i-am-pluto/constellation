// Package cli parses the command line, prints help and writes each route's answer.
package cli

import (
	"strings"

	"constellation/internal/model"
	"constellation/internal/routes"
)

func parseCommandLine(argv []string) (words []string, f routes.Flags, err error) {
	f.Values = map[string][]string{}
	for i := 0; i < len(argv); i++ {
		arg := argv[i]
		switch {
		case arg == "--":
			return append(words, argv[i+1:]...), f, nil
		case arg == "-h":
			f.Set("help", "")
		case strings.HasPrefix(arg, "--"):
			used, err := f.ParseLong(argv[i:])
			if err != nil {
				return nil, f, err
			}
			i += used - 1
		case len(arg) > 1 && arg[0] == '-':
			return nil, f, model.Errorf(model.CodeUsage, "unknown option '%s'", arg)
		default:
			words = append(words, arg)
		}
	}
	return words, f, nil
}
