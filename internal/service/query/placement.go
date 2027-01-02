package query

import (
	"fmt"
	"maps"
	"path"
	"regexp"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/store/repo"
)

// maxExpansion is the most commands one recorded command may stand for.
const maxExpansion = 200

var (
	// placeholder is what a level name in a command looks like, used when the levels cannot be read.
	placeholder = regexp.MustCompile(`<[A-Za-z][A-Za-z0-9_-]*>`)
	// targetValue is what may be put into a command: nothing that ends a word or a quote, or starts a flag.
	targetValue = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:/-]*$`)
	// variable is a plain environment variable, which a loop's shell fills in.
	variable = regexp.MustCompile(`^\$[A-Z_][A-Z0-9_]*`)
	// strayDollar is `$` not directly before such a name: `$'…'`, `${…}`, `$(…)` and the like.
	strayDollar = regexp.MustCompile(`\$([^A-Z_]|$)`)
	nameGoesOn  = regexp.MustCompile(`^[A-Za-z0-9_<]`)
	programName = regexp.MustCompile(`^[A-Za-z0-9._/-]+$`)
	// runsAnother takes the program to run from a later word.
	runsAnother = []string{"env", "timeout", "nohup", "time", "nice", "ionice", "xargs", "stdbuf", "setsid", "taskset",
		"chroot", "flock", "watch", "sudo", "doas", "su", "sh", "bash", "zsh", "dash", "eval", "exec", "command",
		".", "source", "builtin", "coproc", "trap", "busybox", "strace", "unshare", "parallel", "runuser"}
)

// Expander turns a recorded command with `<level>` in it into one command for each place the app runs.
type Expander struct {
	env    *model.Environment
	broken bool
}

// NewExpander reads the environment as it is now.
func NewExpander(contextDir string) Expander {
	env, err := repo.ReadEnvironment(contextDir)
	return Expander{env: env, broken: err != nil}
}

// unfilled is the first `<name>` left in the command, "" when there is none. `<window>` is the time
// range of a loop, which fills it in itself.
func unfilled(command string, filled []string) string {
	for _, found := range placeholder.FindAllString(command, -1) {
		if found != "<window>" && !slices.Contains(filled, found[1:len(found)-1]) {
			return found
		}
	}
	return ""
}

// bareBrace says whether the command has a `{` outside quotes, `%{format}` aside.
func bareBrace(command string) bool {
	var quote, previous rune
	for _, r := range command {
		switch {
		case quote != 0:
			if r == quote {
				quote = 0
			}
		case r == '\'' || r == '"':
			quote = r
		case r == '{' && previous != '%':
			return true
		}
		previous = r
	}
	return false
}

// buildsName says whether a `$` could do more than stand for a variable of the user's: `$AWS_<cell>`
// lets a value pick the variable.
func buildsName(command string) bool {
	if strayDollar.MatchString(command) {
		return true
	}
	// Quotes are taken out: the shell joins what they part, as in `$A''<cell>`.
	bare := strings.NewReplacer(`"`, "", "'", "").Replace(command)
	for i := strings.IndexByte(bare, '$'); i >= 0; i = strings.IndexByte(bare, '$') {
		found := variable.FindString(bare[i:])
		if found == "" || nameGoesOn.MatchString(bare[i+len(found):]) {
			return true
		}
		bare = bare[i+len(found):]
	}
	return false
}

// chooses says why a value put at mark could decide more than an argument, "" when it cannot. It
// does not try to follow what a shell or a wrapper would make of the command, and refuses instead.
func chooses(command, mark string) string {
	// A shell, which a loop goes through, could build a name or a flag out of these.
	if strings.ContainsAny(command, "`\\") || buildsName(command) {
		return mark + " cannot be filled in a command with a backslash, a backquote or a $ other than a $NAME apart from it"
	}
	// A shell would make several words, maybe flags, of `{a,b}`.
	if bareBrace(command) {
		return mark + " cannot be filled in a command with an unquoted brace"
	}
	words := strings.Fields(command)
	// Quotes are taken out: the program that gets the word does not see them.
	unquote := strings.NewReplacer(`"`, "", "'", "")
	for _, word := range words {
		bare := unquote.Replace(word)
		at := strings.Index(bare, mark)
		if at < 0 {
			continue
		}
		// An unset variable leaves what follows it to start the word: `$X-<cell>` can spell `-delete`.
		if strings.HasPrefix(bare, "$") {
			return mark + " would be in a word that starts with a variable"
		}
		// In a flag, a value may only follow `=`: `-d<cell>` would spell `-delete`.
		if strings.HasPrefix(bare, "-") && !strings.Contains(bare[:at], "=") {
			return mark + " would choose a flag"
		}
	}
	// The program has to be plain to see: not an assignment, a quoted word or one that runs another.
	if len(words) == 0 || !programName.MatchString(words[0]) || slices.Contains(runsAnother, path.Base(words[0])) {
		return mark + " needs a command that starts with the program it runs, not with an assignment, a wrapper or a shell"
	}
	return ""
}

// Expand is the commands that a recorded one stands for, or why it stands for none that can be used.
// A command without a placeholder stands for itself.
func (e Expander) Expand(p *model.Placement, where map[string][]string, command string) (commands []string, why string) {
	if found := unfilled(command, nil); found != "" {
		switch {
		case e.broken:
			return nil, model.EnvironmentFile + " cannot be read, so " + found + " cannot be filled"
		case p != nil && e.env == nil:
			return nil, "there is no " + model.EnvironmentFile + ", so " + found + " cannot be filled"
		}
	}
	var used []string
	if e.env != nil {
		for _, level := range e.env.Levels {
			if strings.Contains(command, "<"+level+">") {
				used = append(used, level)
			}
		}
	}
	// An app that says where it runs means `<name>` as a placeholder: a misspelled one must not be run as text.
	if p != nil {
		if found := unfilled(command, used); found != "" {
			return nil, found + " is not a level of " + model.EnvironmentFile
		}
	}
	if len(used) == 0 {
		return []string{command}, ""
	}
	switch {
	case p == nil:
		return nil, "the app has no placement to fill <" + used[0] + "> from"
	case p.Lookup != nil:
		return nil, "placement is looked up, so <" + used[0] + "> cannot be filled"
	case p.None != "":
		return nil, "the app's placement is none"
	}
	for _, level := range used {
		if why := chooses(command, "<"+level+">"); why != "" {
			return nil, why
		}
	}
	matched := false
	for i, target := range e.env.Targets {
		if !slices.ContainsFunc(p.Targets, func(t model.PlacementTarget) bool { return e.env.Places(t, target) }) ||
			where != nil && !e.env.Selects(where, target) {
			continue
		}
		matched = true
		pairs := make([]string, 0, 2*len(used))
		for _, level := range used {
			value, ok := target[level]
			if !ok {
				return nil, fmt.Sprintf("targets[%d] has no %s", i, level)
			}
			if !targetValue.MatchString(value) || strings.Contains(value, "..") {
				return nil, fmt.Sprintf("the %s of targets[%d] cannot be put in a command", level, i)
			}
			pairs = append(pairs, "<"+level+">", value)
		}
		if expanded := strings.NewReplacer(pairs...).Replace(command); !slices.Contains(commands, expanded) {
			commands = append(commands, expanded)
		}
	}
	switch {
	case !matched:
		return nil, "no listed target matches its placement"
	case len(commands) > maxExpansion:
		return nil, fmt.Sprintf("it stands for %d commands, more than %d", len(commands), maxExpansion)
	}
	return commands, ""
}

// placed is the placement with the targets each entry selects, and why none are listed when they
// cannot be.
func placed(contextDir string, p *model.Placement) (*model.Placement, []string) {
	if p == nil || len(p.Targets) == 0 {
		return p, nil
	}
	env, err := repo.ReadEnvironment(contextDir)
	switch {
	case err != nil:
		return p, []string{model.EnvironmentFile + " cannot be read: the targets of the placement are not listed"}
	case env == nil:
		return p, []string{"there is no " + model.EnvironmentFile + ": the targets of the placement are not listed"}
	}
	var warnings []string
	if env.Source != nil {
		warnings = append(warnings, "the targets listed in "+model.EnvironmentFile+" may not be all of them; its source says where the full list is")
	}
	out := *p
	out.Targets = slices.Clone(p.Targets)
	for i := range out.Targets {
		for _, target := range env.Targets {
			if env.Places(out.Targets[i], target) {
				out.Targets[i].Matched = append(out.Targets[i].Matched, target)
			}
		}
		if len(out.Targets[i].Matched) == 0 {
			warnings = append(warnings, fmt.Sprintf("placement.targets[%d] matches no listed target", i))
		}
		for _, part := range []struct {
			name   string
			values map[string][]string
		}{{"where", out.Targets[i].Where}, {"except", out.Targets[i].Except}} {
			for _, level := range slices.Sorted(maps.Keys(part.values)) {
				for j, value := range part.values[level] {
					if !slices.ContainsFunc(env.Targets, func(t map[string]string) bool { return t[level] == value }) {
						warnings = append(warnings, fmt.Sprintf("no listed target has placement.targets[%d].%s.%s[%d]", i, part.name, level, j))
					}
				}
			}
		}
	}
	return &out, warnings
}

// LookupRefusal is why a command that looks up a placement cannot run: nothing fills it in.
func LookupRefusal(command string) string {
	if found := unfilled(command, nil); found != "" {
		return found + " is not filled in for a lookup"
	}
	return ""
}

// Environment answers with what environment.md says, or why it says nothing.
func (x *Index) Environment() (model.EnvironmentAnswer, error) {
	out := model.EnvironmentAnswer{File: x.ContextDir + "/" + model.EnvironmentFile}
	env, err := repo.ReadEnvironment(x.ContextDir)
	switch {
	case err != nil:
		out.Reason = model.ReasonFileBroken
	case env == nil:
		out.Reason = model.ReasonNoEnvironment
	default:
		out.Found, out.Environment = true, env
	}
	return out, nil
}
