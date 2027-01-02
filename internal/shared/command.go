package shared

import (
	"regexp"
	"slices"
	"strings"
)

// A command passes secrets in ways the text alone does not show: which flag or variable carries one
// depends on the program.
var flagRules = []*regexp.Regexp{
	regexp.MustCompile(`(?s)\slogin(?:\s.*)?\s-p`),
	regexp.MustCompile(`(?s)\bsshpass\b.*\s-p`),
	regexp.MustCompile(`(?s)\bmongo(?:sh)?\b.*\s-p`),
	regexp.MustCompile(`(?s)\bredis-cli\b.*\s(?:-a|--pass)`),
	regexp.MustCompile(`(?i:cookie):\s*[^\s]`),
	regexp.MustCompile(`(?s)\bcurl\b.*\s(?:-[a-zA-Z]*b|--cookie)[ \t=]*[^\s]*=`),
	regexp.MustCompile(`\bntfy\.sh/[\w-]`),
}

// What a value rule captures is the secret, unless it only refers to a variable.
var valueRules = []*regexp.Regexp{
	// Options may come before or after the words that name the command.
	regexp.MustCompile(`\bconfigure\b[^\n]*?\sset\s(?:[^\n]*?\s)?\S*(?:secret|token|password|key)\S*\s+(\S+)`),
	regexp.MustCompile(`\bsecret\s+set\b[^\n]*?\s(?:--body|-b)[ \t=]*(\S+)`),
	regexp.MustCompile(`\b(?:MYSQL_PWD|REDISCLI_AUTH)=(\S+)`),
}

var (
	// `ssh login -p 2222` names a host and its port.
	sshLoginHost  = regexp.MustCompile(`\b(ssh\s+(?:[\w.-]+@)?)login\b`)
	mysqlProgram  = regexp.MustCompile(`\b(?:mysql|mariadb)[\w-]*`)
	mysqlPassword = regexp.MustCompile(`\s-p([^\s]+)`)
	// `-p3306:3306` publishes a port.
	portMapping = regexp.MustCompile(`^(?:[\d.]+:)?\d+:\d+$`)
	// containerUser is the user and group of `docker run` or `exec` itself. Only switches known to take no
	// value may come before it: past any other option, the `-u` may belong to what runs in the container.
	containerUser = regexp.MustCompile(`(\b(?:docker|podman)(?:\s+compose)?(?:\s+container)?\s+(?:run|exec)` +
		`(?:\s+(?:-[itdT]+|--(?:rm|init|privileged|detach|interactive|tty)))*)` +
		`\s+(?:-[itdT]*u|--user)[ \t=]*[\w.-]+:[\w.-]+`)
	userPassword = regexp.MustCompile(`(?:^|\s)(?:-[a-zA-Z]*[uU]|--(?:proxy-)?user)[ \t]*=?[ \t]*([\w.$\\{}@%+-]*):([^\s]+)`)
	variableOnly = regexp.MustCompile(`^(?:` + variable + `)$`)
	// Quotes only hide where a value starts, also those escaped for a remote shell.
	unquote = strings.NewReplacer(`\"`, "", `\'`, "", `"`, "", `'`, "")
)

// CommandFlagsSecret says whether a flag or variable of the command carries a credential. Such a
// command is withheld whole: where the secret starts and ends is not certain.
func CommandFlagsSecret(command string) bool {
	text := sshLoginHost.ReplaceAllString(unquote.Replace(command), "${1}host")
	if slices.ContainsFunc(flagRules, func(r *regexp.Regexp) bool { return r.MatchString(text) }) {
		return true
	}
	literal := func(match []string) bool { return !variableOnly.MatchString(match[len(match)-1]) }
	for _, r := range valueRules {
		if slices.ContainsFunc(r.FindAllStringSubmatch(text, -1), literal) {
			return true
		}
	}
	if at := mysqlProgram.FindStringIndex(text); at != nil {
		for _, m := range mysqlPassword.FindAllStringSubmatch(text[at[0]:], -1) {
			if !portMapping.MatchString(m[1]) {
				return true
			}
		}
	}
	text = containerUser.ReplaceAllString(text, "${1}")
	return slices.ContainsFunc(userPassword.FindAllStringSubmatch(text, -1), func(m []string) bool {
		// `1000:1000` is a user and group id.
		return literal(m) && !(isNumber(m[1]) && isNumber(m[2]))
	})
}

func isNumber(text string) bool {
	return text != "" && strings.Trim(text, "0123456789") == ""
}

// CommandHoldsSecret says whether any part of the command seems to carry a credential.
func CommandHoldsSecret(command string) bool {
	if CommandFlagsSecret(command) {
		return true
	}
	_, found := RedactCounting(command)
	return found > 0
}

// RedactCommand is a recorded command as it may be shown.
func RedactCommand(command string) string {
	if CommandFlagsSecret(command) {
		return Redacted
	}
	return Redact(command)
}
