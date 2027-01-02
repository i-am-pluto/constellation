package learn

import (
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

// origin is where and when a command ran; either is "" when not recorded.
type origin struct{ repo, day string }

// places names the repo of a directory, each looked up once.
type places struct {
	home  string
	names map[string]string
}

// repo is the root of the directory's repo, or the directory itself, as a ~/… path.
func (p *places) repo(dir string) string {
	if dir == "" {
		return ""
	}
	name, known := p.names[dir]
	if !known {
		root, ok := repo.Root(dir)
		if !ok {
			root = dir
		}
		name = p.short(root)
		p.names[dir] = name
	}
	return name
}

// short writes a path under home as ~/…, with what looks like a secret in it redacted.
func (p *places) short(dir string) string {
	dir = filepath.Clean(dir)
	if rel, err := filepath.Rel(p.home, dir); err == nil && filepath.IsLocal(rel) {
		dir = filepath.ToSlash(filepath.Join("~", rel))
	}
	return shared.Redact(dir)
}

// wanted is the --repo values as repo writes them.
func (p *places) wanted(repos []string) map[string]bool {
	wanted := map[string]bool{}
	for _, name := range repos {
		if rest, home := strings.CutPrefix(name, "~/"); home {
			name = filepath.Join(p.home, rest)
		}
		wanted[p.short(name)] = true
	}
	return wanted
}

// day is the date of an RFC 3339 time.
func day(at string) string {
	if len(at) < len(time.DateOnly) {
		return ""
	}
	return at[:len(time.DateOnly)]
}

var (
	// bashTime is the comment bash writes before a command when it records times.
	bashTime = regexp.MustCompile(`^#(\d{9,11})$`)
	// zshTime is the prefix of zsh's extended history.
	zshTime = regexp.MustCompile(`^: (\d{9,11}):\d+;`)
)

// shellTime reads what a history line says of time: the day it sets, if any, and the line without it.
func shellTime(line []byte) (rest []byte, at string, dated bool) {
	if len(line) == 0 || line[0] != '#' && line[0] != ':' {
		return line, "", false
	}
	m, rest := bashTime.FindSubmatch(line), []byte(nil)
	if m == nil {
		if m = zshTime.FindSubmatch(line); m == nil {
			return line, "", false
		}
		rest = line[len(m[0]):]
	}
	seconds, err := strconv.ParseInt(string(m[1]), 10, 64)
	if err != nil {
		return line, "", false
	}
	return rest, time.Unix(seconds, 0).UTC().Format(time.DateOnly), true
}
