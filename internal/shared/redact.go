package shared

import (
	"regexp"
	"strings"

	"github.com/dlclark/regexp2"
)

const Redacted = "[redacted]"

const secretNames = `token|secret|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization`

// SecretKey matches a key whose value is a secret, unless it only names one (`env:NAME`).
var SecretKey = regexp.MustCompile(`(?i)` + secretNames)

// A whole quoted value, else everything up to the next blank or quote (so `ab&cd` and `ab;cd` go entirely).
const secretValue = `(?!["']?(?:env:|\[redacted\]|(?:bearer|basic)\s))` +
	`(?:"(?:[^"\\\n]|\\.)+"|'[^'\n]+'|["']?[^\s"'` + "`" + `]+)`

var secretPatterns = []*regexp2.Regexp{
	// PEM private keys, whole block (or to the end of the text when it was cut off).
	regexp2.MustCompile(`-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\z)`, regexp2.None),
	// URL passwords written unencoded, with `/`, `?` or `#` in them. `host:8000/…` is a port, not a password.
	regexp2.MustCompile(`(?<=\b[a-z][a-z0-9+.-]*://)[^\s/?#:@"'<>\[]*:(?!\d{1,5}(?:[/?#]|\z))[^\s/?#@"'<>]*[/?#][^\s"'<>]*(?=@)`, regexp2.IgnoreCase),
	// Other credentials in a URL. The last `@` of the authority ends them.
	regexp2.MustCompile(`(?<=\b[a-z][a-z0-9+.-]*://)(?!\[redacted\]@)[^\s/?#"'<>]+(?=@)`, regexp2.IgnoreCase),
	// Token shapes that are secrets wherever they appear.
	regexp2.MustCompile(`\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{20,}|glpat-[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{16})`, regexp2.None),
	regexp2.MustCompile(`\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}`, regexp2.None),
	// `Bearer …` and `Basic …`; the lookahead keeps prose such as "basic authentication".
	regexp2.MustCompile(`(?<=\b(?:[Bb]earer|BEARER|[Bb]asic|BASIC)\s+)(?!env:)(?=[A-Za-z0-9._~+/-]*(?:[0-9+/=]|[a-z][A-Z]))[A-Za-z0-9._~+/-]{8,}=*`, regexp2.None),
	// `API_TOKEN=value`, `password: "a value"`, `"secret": "value"`.
	regexp2.MustCompile(`(?<=(?:`+secretNames+`)[\w.-]*["']?\s*[:=]\s*)`+secretValue, regexp2.IgnoreCase),
	// `--password value`.
	regexp2.MustCompile(`(?<=--[\w-]*(?:`+secretNames+`)[\w-]*[ \t]+)(?!-)`+secretValue, regexp2.IgnoreCase),
}

// Redact replaces what looks like a secret in free text.
func Redact(text string) string {
	out, _ := RedactCounting(text)
	return out
}

// RedactCounting is Redact that also says how many replacements it made.
func RedactCounting(text string) (string, int) {
	found := 0
	for _, pattern := range secretPatterns {
		out, err := pattern.ReplaceFunc(text, func(m regexp2.Match) string {
			found++
			match := m.String()
			if len(match) > 1 && (match[0] == '"' || match[0] == '\'') && strings.HasSuffix(match, match[:1]) {
				return match[:1] + Redacted + match[:1]
			}
			return Redacted
		}, -1, -1)
		if err != nil {
			// Never pass through text that could not be checked.
			return Redacted, found + 1
		}
		text = out
	}
	return text, found
}
