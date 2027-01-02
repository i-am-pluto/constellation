// Package learn reads past work for what is worth recording in the context repo.
package learn

import (
	"bytes"
	"cmp"
	"errors"
	"io/fs"
	"os"
	"slices"
	"strings"
	"time"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/history"
)

const (
	maxCommands = 150
	// maxCommandBytes keeps a pasted script from filling the answer.
	maxCommandBytes = 2000
)

// collector counts the commands of the files read so far.
type collector struct {
	source string
	// secret remembers each command's verdict, as the same ones repeat and checking is not free.
	secret map[string]bool
	found  map[string]*model.ScanCommand
	answer model.ScanAnswer
	match  string
	// calls are the ids counted, as a resumed session copies the earlier ones; yielded are the sources
	// that a call was found in.
	calls, yielded map[string]bool
	// opened are the sources that had a file to read.
	opened map[string]bool
	places places
	wanted map[string]bool
	since  string
	// at is the origin of the text being read.
	at origin
	// repos, when set, counts commands per repo in place of collecting them.
	repos map[string]*model.RepoActivity
}

// Scan answers which commands past sessions and shell history ran against the outside world, without
// any that seems to carry a secret.
func Scan(req model.ScanRequest) (model.ScanAnswer, error) {
	sources := req.Sources
	if len(sources) == 0 {
		sources = model.ScanSources
	}
	c := newCollector(req)
	if err := c.read(sources); err != nil {
		return model.ScanAnswer{}, err
	}
	return c.result(), nil
}

// Repos answers in which repos sessions ran such commands, showing none of them.
func Repos(req model.ScanRequest) (model.ReposAnswer, error) {
	sources := req.Sources
	if len(sources) == 0 {
		sources = model.ScanSources
	}
	c := newCollector(req)
	c.repos = map[string]*model.RepoActivity{}
	// Shell history names no repo.
	sources = slices.DeleteFunc(slices.Clone(sources), func(s string) bool { return s == model.SourceShell })
	if err := c.read(sources); err != nil {
		return model.ReposAnswer{}, err
	}
	answer := model.ReposAnswer{Repos: []model.RepoActivity{}, Dropped: c.answer.Dropped,
		SkippedLines: c.answer.SkippedLines, Unrecognized: c.answer.Unrecognized}
	for _, activity := range c.repos {
		answer.Repos = append(answer.Repos, *activity)
	}
	slices.SortFunc(answer.Repos, func(a, b model.RepoActivity) int {
		return cmp.Or(cmp.Compare(b.Commands, a.Commands), strings.Compare(a.Repo, b.Repo))
	})
	return answer, nil
}

func newCollector(req model.ScanRequest) *collector {
	c := &collector{secret: map[string]bool{}, found: map[string]*model.ScanCommand{}, match: req.Match,
		calls: map[string]bool{}, yielded: map[string]bool{}, opened: map[string]bool{}, since: req.Since,
		places: places{home: shared.HomeDir(), names: map[string]string{}}}
	if len(req.Repos) > 0 {
		c.wanted = c.places.wanted(req.Repos)
	}
	return c
}

func (c *collector) read(sources []string) error {
	files, err := history.Files(c.places.home, sources)
	if err != nil {
		return err
	}
	for _, file := range files {
		// A file not written since then holds nothing newer.
		if c.since != "" {
			if stat, err := os.Stat(file.Path); err == nil && stat.ModTime().UTC().Format(time.DateOnly) < c.since {
				continue
			}
		}
		c.source, c.at = file.Source, origin{}
		c.opened[file.Source] = true
		var session history.Session
		read := func(line []byte) { c.transcript(&session, line) }
		var shell shellLines
		if file.Source == model.SourceShell {
			read = func(line []byte) {
				rest, at, dated := shellTime(line)
				if dated {
					shell.flush(c.shell)
					c.at.day = at
				}
				// bash writes the time on a line of its own.
				if rest == nil {
					return
				}
				shell.add(rest, c.shell)
				// The time was that of this command only.
				if len(shell.pending) == 0 {
					c.at.day = ""
				}
			}
		}
		skipped, err := history.EachLine(file.Path, read)
		if err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
		shell.flush(c.shell)
		c.answer.SkippedLines += skipped
	}
	// A format that changed must not read as a history with nothing in it.
	for _, source := range sources {
		if source != model.SourceShell && c.opened[source] && !c.yielded[source] {
			c.answer.Unrecognized = append(c.answer.Unrecognized, source)
		}
	}
	return nil
}

// shell reads a command of a history file, which names no repo.
func (c *collector) shell(text string) {
	if c.since == "" || c.at.day >= c.since {
		c.text(text)
	}
}

// shellLines joins the lines of a history file that a backslash continues.
type shellLines struct{ pending []byte }

func (s *shellLines) add(line []byte, text func(string)) {
	if len(s.pending) == 0 && !mentionsProgram(line) && !bytes.HasSuffix(line, []byte(`\`)) {
		return
	}
	s.pending = append(s.pending, line...)
	if bytes.HasSuffix(line, []byte(`\`)) && len(s.pending) < maxSpan {
		s.pending = append(s.pending, '\n')
		return
	}
	s.flush(text)
}

func (s *shellLines) flush(text func(string)) {
	if len(s.pending) > 0 {
		text(string(s.pending))
		s.pending = s.pending[:0]
	}
}

// mentionsProgram is a cheap test that spares decoding the lines that cannot hold a command.
func mentionsProgram(line []byte) bool {
	return slices.ContainsFunc(programs, func(name string) bool { return bytes.Contains(line, []byte(name)) })
}

// transcript decodes only the lines that can tell something: those of calls naming a program, and
// headers. Until a source has shown a call, every call line is decoded, to tell whether it is readable.
func (c *collector) transcript(session *history.Session, line []byte) {
	call, header := history.Marks(line)
	if !header && !(call && (!c.yielded[c.source] || mentionsProgram(line))) {
		return
	}
	calls, ok := session.Calls(line)
	if !ok {
		c.answer.SkippedLines++
		return
	}
	for _, call := range calls {
		c.yielded[c.source] = true
		c.at = origin{repo: c.places.repo(call.Dir), day: day(call.Time)}
		if c.wanted != nil && !c.wanted[c.at.repo] || c.since != "" && c.at.day < c.since {
			continue
		}
		// Some providers number calls per conversation, so the id alone does not tell two apart.
		if call.ID != "" {
			id := strings.Join([]string{c.source, call.ID, call.Time, call.Command}, "\x00")
			if c.calls[id] {
				continue
			}
			c.calls[id] = true
		}
		if call.Wrapper != "" && shared.CommandHoldsSecret(call.Wrapper) {
			c.answer.Dropped++
			continue
		}
		c.text(call.Command)
	}
}

func (c *collector) text(text string) { eachCommand(text, c.add) }

func (c *collector) add(whole, command string) {
	secret, checked := c.secret[whole]
	if len(whole) > maxChecked {
		secret = true
	} else if !checked {
		secret = shared.CommandHoldsSecret(whole)
		c.secret[strings.Clone(whole)] = secret
	}
	// Dropped before --match is applied, so the count cannot be used to guess at what was dropped.
	if secret {
		c.answer.Dropped++
		return
	}
	if !strings.Contains(command, c.match) {
		return
	}
	if c.repos != nil {
		c.active()
		return
	}
	found := c.found[command]
	if found == nil {
		// A copy: the command is a part of what may be a very long string.
		command = strings.Clone(command)
		found = &model.ScanCommand{Command: command}
		c.found[command] = found
	}
	found.Count++
	found.Last = max(found.Last, c.at.day)
	if c.at.repo != "" && !slices.Contains(found.Repos, c.at.repo) {
		found.Repos = append(found.Repos, c.at.repo)
	}
	if !slices.Contains(found.Sources, c.source) {
		found.Sources = append(found.Sources, c.source)
	}
}

// active counts a command for its repo.
func (c *collector) active() {
	if c.at.repo == "" {
		return
	}
	activity := c.repos[c.at.repo]
	if activity == nil {
		activity = &model.RepoActivity{Repo: c.at.repo}
		c.repos[c.at.repo] = activity
	}
	activity.Commands++
	activity.Last = max(activity.Last, c.at.day)
}

// result is the commands run most often first.
func (c *collector) result() model.ScanAnswer {
	all := make([]*model.ScanCommand, 0, len(c.found))
	for _, command := range c.found {
		all = append(all, command)
	}
	slices.SortFunc(all, func(a, b *model.ScanCommand) int {
		return cmp.Or(cmp.Compare(b.Count, a.Count), strings.Compare(a.Command, b.Command))
	})
	c.answer.Truncated = len(all) > maxCommands
	all = all[:min(len(all), maxCommands)]
	c.answer.Commands = make([]model.ScanCommand, len(all))
	for i, command := range all {
		slices.Sort(command.Sources)
		slices.Sort(command.Repos)
		if len(command.Command) > maxCommandBytes {
			command.Command = strings.ToValidUTF8(command.Command[:maxCommandBytes], "") + "…"
		}
		c.answer.Commands[i] = *command
	}
	return c.answer
}
