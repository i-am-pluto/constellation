package learn

import (
	"regexp"
	"slices"
	"strings"
)

// maxSpan bounds how far a quote is followed, so that a stray apostrophe cannot make the scan quadratic.
const maxSpan = 16 << 10

// programs are the ones that reach something outside a repo.
var programs = []string{
	"ssh", "kubectl", "helm", "spark-shell", "spark-submit", "psql", "mysql", "mariadb", "mongosh", "redis-cli", "airflow",
	"argo", "docker", "curl", "gh", "aws", "gcloud", "az", "vercel", "terraform", "journalctl", "systemctl",
}

var (
	continuation = regexp.MustCompile(`[ \t]*\\\r?\n[ \t]*`)
	// assignments is the `NAME=value` prefix of a command.
	assignments = regexp.MustCompile(`^(?:[A-Za-z_]\w*=(?:"(?:[^"\\]|\\.)*"|'[^']*'|\$\([^)\n]*\)|[^\s;|&"'])*[ \t]+)+`)
)

// eachCommand calls fn for every command of one of the programs in the text: whole is it with its
// `NAME=value` prefix, command without.
func eachCommand(text string, fn func(whole, command string)) {
	if strings.IndexByte(text, '\\') >= 0 {
		text = continuation.ReplaceAllString(text, " ")
	}
	for {
		text = strings.TrimLeft(text, " \t\r\n")
		if text == "" {
			return
		}
		start := len(assignments.FindString(text))
		wanted := runsProgram(text[start:])
		// Only a wanted command's quotes may run over lines: elsewhere an apostrophe is likely prose.
		end, next := commandEnd(text, wanted)
		if wanted && end > start {
			fn(text[:end], strings.TrimRight(text[start:end], " \t\r\n"))
		}
		text = text[next:]
	}
}

// runsProgram says whether text starts with one of the programs and an argument for it. It reads no further.
func runsProgram(text string) bool {
	end := strings.IndexAny(text, " \t\r\n;|&")
	if end < 0 || !slices.Contains(programs, text[:end]) {
		return false
	}
	argument := strings.TrimLeft(text[end:], " \t")
	return argument != "" && !strings.ContainsRune("\r\n;|&", rune(argument[0]))
}

// commandEnd is where the command at the start of text stops, and where the next one may start: at a
// `;`, `&&`, `|` or end of line outside quotes. A quote that is never closed ends with its line.
func commandEnd(text string, quotesSpanLines bool) (end, next int) {
	window := text[:min(len(text), maxSpan)]
	var quote byte
	for i := 0; i < len(window); i++ {
		c := window[i]
		switch {
		case c == '\n' && (quote == 0 || !quotesSpanLines):
			return i, i + 1
		case c == '\\' && quote != '\'':
			i++
		case quote != 0:
			if c == quote {
				quote = 0
			}
		case c == '"' || c == '\'':
			quote = c
		case c == ';' || c == '|':
			return i, i + 1
		case c == '&' && i+1 < len(window) && window[i+1] == '&':
			return i, i + 2
		}
	}
	if quote != 0 {
		if i := strings.IndexByte(window, '\n'); i >= 0 {
			return i, i + 1
		}
	}
	return len(window), len(window)
}
