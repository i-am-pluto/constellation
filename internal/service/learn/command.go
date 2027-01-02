package learn

import (
	"path"
	"regexp"
	"slices"
	"strings"
)

// maxSpan bounds how far a quote is followed, so that a stray apostrophe cannot make the scan quadratic.
const maxSpan = 16 << 10

// maxChecked is the longest command, heredocs included, that is checked for secrets; a longer one is
// dropped, as checking it costs too much and it must not pass unchecked.
const maxChecked = 64 << 10

// programs are the ones that reach something outside a repo.
var programs = []string{
	"ssh", "kubectl", "helm", "spark-shell", "spark-submit", "psql", "mysql", "mariadb", "mongosh", "redis-cli", "airflow",
	"argo", "docker", "curl", "gh", "aws", "gcloud", "az", "vercel", "terraform", "journalctl", "systemctl",
	"scp", "rsync", "argocd", "flyctl", "wrangler",
}

// wrappers run the command that follows them; each lists its options that take the next word.
var wrappers = map[string]string{
	"sudo": "ughpCDrtU", "env": "uC", "timeout": "ks", "time": "", "nohup": "",
	"if": "", "then": "", "else": "", "do": "",
}

var (
	continuation = regexp.MustCompile(`[ \t]*\\\r?\n[ \t]*`)
	// assignments is the `NAME=value` prefix of a command.
	assignments = regexp.MustCompile(`^(?:[A-Za-z_]\w*=(?:"(?:[^"\\]|\\.)*"|'[^']*'|\$\([^)\n]*\)|\$[^(\s;|&"'$]|\$\$|[^\s;|&"'$])*\$?[ \t]+)+`)
	// substitution is the start of `NAME=$(command)`.
	substitution = regexp.MustCompile(`^[A-Za-z_]\w*="?\$\([ \t]*`)
	// heredoc is the opening of one; the word that closes it is in one of the groups.
	heredocOpening = regexp.MustCompile(`^<<(-?)[ \t]*(?:'([A-Za-z_]\w*)'|"([A-Za-z_]\w*)"|\\?([A-Za-z_]\w*))(?:[\s;|&<>]|$)`)
)

// eachCommand calls fn for every command of one of the programs in the text: whole is it as written,
// with what precedes it and its heredocs, command from the program on, without them.
func eachCommand(text string, fn func(whole, command string)) {
	if strings.IndexByte(text, '\\') >= 0 {
		text = continuation.ReplaceAllString(text, " ")
	}
	var docs heredocs
	for {
		text = strings.TrimLeft(text, " \t\r\n")
		if text == "" {
			return
		}
		start, substituted := programStart(text)
		wanted := runsProgram(text[start:])
		// Only a wanted command's quotes may run over lines: elsewhere an apostrophe is likely prose.
		s := nextSegment(text, wanted, &docs)
		if wanted && s.cut > start {
			command := strings.TrimRight(text[start:s.cut], " \t\r\n")
			if substituted {
				command = strings.TrimRight(strings.TrimSuffix(strings.TrimSuffix(command, `"`), ")"), " \t")
			}
			fn(text[:s.end], command)
		}
		text = text[s.next:]
	}
}

// programStart is where the program is, after assignments, wrappers such as `sudo` and its directory.
func programStart(text string) (start int, substituted bool) {
	for {
		rest := text[start:]
		if m := assignments.FindString(rest); m != "" {
			start += len(m)
			continue
		}
		// Only a substitution with nothing after it is the command itself, which assignments leave.
		if m := substitution.FindString(rest); m != "" {
			start, substituted = start+len(m), true
			continue
		}
		word, after := nextWord(rest)
		takesValue, wraps := wrappers[path.Base(word)]
		if !wraps || after == len(rest) {
			if strings.HasPrefix(word, "/") {
				start += strings.LastIndexByte(word, '/') + 1
			}
			return start, substituted
		}
		start += after
		for {
			option, after := nextWord(text[start:])
			if !strings.HasPrefix(option, "-") {
				break
			}
			start += after
			if len(option) == 2 && strings.IndexByte(takesValue, option[1]) >= 0 {
				_, after = nextWord(text[start:])
				start += after
			}
		}
		// `timeout` is followed by how long.
		if path.Base(word) == "timeout" {
			_, after = nextWord(text[start:])
			start += after
		}
	}
}

// nextWord is the word text starts with, and where the one after it starts.
func nextWord(text string) (word string, after int) {
	end := strings.IndexAny(text, " \t\r\n;|&")
	if end < 0 {
		return text, len(text)
	}
	after = end
	for after < len(text) && (text[after] == ' ' || text[after] == '\t') {
		after++
	}
	return text[:end], after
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

// segment is one command of a text: it ends at end, its words at cut where a heredoc body starts, and
// the next command may start at next.
type segment struct{ cut, end, next int }

type heredoc struct {
	word string
	// tabs says that the closing word may be indented, as `<<-` allows.
	tabs bool
}

// heredocs is what is known of the heredocs of a text.
type heredocs struct {
	// open are those whose bodies have not started yet.
	open []heredoc
	// off is set once a heredoc led nowhere: looking for more would scan the same text again and again.
	off bool
}

// nextSegment reads the command at the start of text, which stops at a `;`, `&&`, `|` or end of line
// outside quotes. A quote that is never closed ends with its line. The bodies of open heredocs belong to
// the command being read when their line ends.
func nextSegment(text string, quotesSpanLines bool, docs *heredocs) segment {
	limit := min(len(text), maxSpan)
	cut := -1
	at := func(end, next int) segment {
		if cut < 0 || cut > end {
			return segment{end, end, next}
		}
		return segment{cut, end, next}
	}
	var quote byte
	quoteStart := 0
	// In a comment or in `((…))`, `<<` opens nothing.
	comment, arithmetic := false, false
	for i := 0; i < limit; i++ {
		c := text[i]
		if c == '\n' {
			comment = false
		}
		switch {
		case c == '\n' && len(docs.open) > 0:
			if cut < 0 {
				cut = i
			}
			i += bodies(text[i+1:], docs.open)
			docs.open = nil
			if quote == 0 || !quotesSpanLines {
				return at(i+1, min(i+2, len(text)))
			}
			limit = min(len(text), i+maxSpan)
		case c == '\n' && (quote == 0 || !quotesSpanLines):
			return at(i, i+1)
		case c == '<' && !docs.off && !comment && !arithmetic && (quote == 0 || quote == '"' && inSubstitution(text[quoteStart:i])):
			if strings.HasPrefix(text[i:], "<<<") {
				i += 2
			} else if m := heredocOpening.FindStringSubmatch(text[i:min(len(text), i+200)]); m != nil {
				docs.open = append(docs.open, heredoc{word: m[2] + m[3] + m[4], tabs: m[1] == "-"})
				// Past the word, so that its quotes are not taken for the command's.
				i += len(strings.TrimRight(m[0], " \t\r\n;|&<>")) - 1
			}
		case c == '\\' && quote != '\'':
			i++
		case quote != 0:
			if c == quote {
				quote = 0
			}
		case c == '"' || c == '\'':
			quote, quoteStart = c, i
		case c == '#' && (i == 0 || text[i-1] == ' ' || text[i-1] == '\t'):
			comment = true
		case c == '(' && strings.HasPrefix(text[i:], "(("):
			arithmetic = true
		case c == ')' && strings.HasPrefix(text[i:], "))"):
			arithmetic = false
		case c == ';' || c == '|':
			return at(i, i+1)
		case c == '&' && i+1 < limit && text[i+1] == '&':
			return at(i, i+2)
		}
	}
	if quote != 0 {
		if i := strings.IndexByte(text[:limit], '\n'); i >= 0 {
			// The heredoc was no such thing: read the command again without, so that it is checked whole.
			if cut >= 0 {
				docs.open, docs.off = nil, true
				return nextSegment(text, quotesSpanLines, docs)
			}
			return at(i, i+1)
		}
	}
	return at(limit, limit)
}

// inSubstitution says whether quoted text has an open `$(`, where a heredoc is one even inside quotes.
func inSubstitution(quoted string) bool {
	return strings.LastIndex(quoted, "$(") > strings.LastIndexByte(quoted, ')')
}

// bodies is how much of text the bodies of the heredocs take, up to the end of the last closing line.
// One that is never closed takes the rest.
func bodies(text string, open []heredoc) int {
	at := 0
	for _, h := range open {
		for {
			if at >= len(text) {
				return len(text)
			}
			line, _, _ := strings.Cut(text[at:], "\n")
			at += len(line) + 1
			if h.tabs {
				line = strings.TrimLeft(line, "\t")
			}
			if strings.TrimRight(line, "\r") == h.word {
				break
			}
		}
	}
	return at - 1
}
