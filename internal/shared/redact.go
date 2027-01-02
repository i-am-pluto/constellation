package shared

import (
	"regexp"
	"strings"

	"github.com/dlclark/regexp2"
)

const Redacted = "[redacted]"

const secretNames = `token|secret|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization`

// A key ending like this names a secret or says something about it: `token_env`, `password_file`.
const namingSuffix = `[_.-](?:env|name|type|header|file|path)`

// SecretKey matches a key whose value is a secret, unless namingKey does too or the value only refers to one.
var (
	SecretKey = regexp.MustCompile(`(?i)` + secretNames)
	namingKey = regexp.MustCompile(`(?i)` + namingSuffix + `$`)
)

// A reference to a variable, or a placeholder, is not the secret. `$lower` and `$x@y` may well be one.
const (
	variable    = `\$(?:\{\w+\}|(?-i:[A-Z_][A-Z0-9_]*))`
	placeholder = `<[A-Za-z][\w .-]*>`
)

var reference = regexp.MustCompile(`(?i)^(?:(?:bearer|basic)\s+)?(?:env:.*|\[redacted\]|` + variable + `|` + placeholder + `|required|optional|none|unset)?$`)

// A whole quoted value, else everything up to the next blank or quote (so `ab&cd` and `ab;cd` go entirely).
const secretValue = `(?!["']?(?:env:|\[redacted\]|(?:bearer|basic)\s|` + placeholder + `|` +
	variable + `(?=["']?(?:[\s;&,)}\]` + "`" + `]|\.(?:\s|\z)|\z))))` +
	// Prose: "the api_key: required." or "password: see the vault".
	`(?!(?:see|must|required|optional|the|an?|your|use[ds]?|ask|stored|kept|set|unset|none|null|empty|missing|true|false|redacted|not|in|from|is|todo|tbd)(?=[.,;:!?)]*(?:[\s` + "`" + `]|\z)))` +
	`(?:"(?:[^"\\\n]|\\.)+"|'[^'\n]+'|["']?[^\s"'` + "`" + `]+)`

var secretPatterns = []*regexp2.Regexp{
	// PEM private keys, whole block (or to the end of the text when it was cut off).
	regexp2.MustCompile(`-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\z)`, regexp2.None),
	// URL passwords written unencoded, with `/`, `?` or `#` in them. `host:8000/…` is a port, not a password.
	regexp2.MustCompile(`(?<=\b[a-z][a-z0-9+.-]*://)[^\s/?#:@"'<>\[]*:(?!\d{1,5}(?:[/?#]|\z))[^\s/?#@"'<>]*[/?#][^\s"'<>]*(?=@)`, regexp2.IgnoreCase),
	// Other credentials in a URL. The last `@` of the authority ends them.
	regexp2.MustCompile(`(?<=\b[a-z][a-z0-9+.-]*://)(?!\[redacted\]@|[\w.%-]*:`+variable+`@)[^\s/?#"'<>]+(?=@)`, regexp2.IgnoreCase),
	// Token shapes that are secrets wherever they appear.
	regexp2.MustCompile(`\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{20,}|glpat-[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{16})`, regexp2.None),
	regexp2.MustCompile(`\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}`, regexp2.None),
	vendorTokens,
	// The signature of a signed URL, and what else an S3 query carries to authorize it.
	regexp2.MustCompile(`(?<=(?:[?&]|&amp;)(?:sig|signature|X-Amz-[\w-]+|X-Goog-Signature)=)`+
		`(?!(?:\[redacted\]|env:\w*|\{[\w.-]+\}|`+placeholder+`|`+variable+`)(?:[&#"'\\\s]|\z))[^\s&#"'<>\\`+"`"+`]+`, regexp2.IgnoreCase),
	// Webhook URLs: whoever has the path can post.
	regexp2.MustCompile(`(?<=\b(?:hooks\.slack\.com/(?:services|workflows|triggers)|discord(?:app)?\.com/api(?:/v\d+)?/webhooks)/)[\w+/-]+`, regexp2.IgnoreCase),
	// `Bearer …` and `Basic …`; the lookahead keeps prose such as "basic authentication".
	regexp2.MustCompile(`(?<=\b(?:[Bb]earer|BEARER|[Bb]asic|BASIC)\s+)(?!env:)(?=[A-Za-z0-9._~+/-]*(?:[0-9+/=]|[a-z][A-Z]))[A-Za-z0-9._~+/-]{8,}=*`, regexp2.None),
	// `API_TOKEN=value`, `password: "a value"`, `"secret": "value"`.
	regexp2.MustCompile(`(?<=(?:`+secretNames+`)[\w.-]*["']?\s*[:=]\s*)(?<!`+namingSuffix+`["']?\s*[:=]\s*)`+secretValue, regexp2.IgnoreCase),
	// `--password value`.
	regexp2.MustCompile(`(?<=--[\w-]*(?:`+secretNames+`)[\w-]*[ \t]+)(?<!`+namingSuffix+`[ \t]+)(?!-)`+secretValue, regexp2.IgnoreCase),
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

// SecretUnder says whether what is under key is a secret; secret says the map holding it already is one.
func SecretUnder(secret bool, key string) bool {
	return !namingKey.MatchString(key) && (secret || SecretKey.MatchString(key))
}

// redactString is the text as it may be shown; secret says it is under a secret-named key.
func redactString(secret bool, text string) string {
	if secret && !reference.MatchString(text) {
		return Redacted
	}
	return Redact(text)
}

// HoldsSecret says whether the text looks like a secret rather than the name of one.
func HoldsSecret(secret bool, text string) bool {
	_, found := RedactCounting(text)
	return found > 0 || (secret && !reference.MatchString(text))
}

// RedactValue is a redacted copy of a decoded YAML or JSON value: every string, and everything
// but booleans and nulls under a secret-named key.
func RedactValue(value any) any { return redactValue(false, value) }

func redactValue(secret bool, value any) any {
	switch v := value.(type) {
	case string:
		return redactString(secret, v)
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			out[i] = redactValue(secret, item)
		}
		return out
	case map[string]any:
		out := make(map[string]any, len(v))
		for k, item := range v {
			out[k] = redactValue(SecretUnder(secret, k), item)
		}
		return out
	case int, int64, uint64, float64:
		if secret {
			return Redacted
		}
	}
	return value
}
