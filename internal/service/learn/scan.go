// Package learn reads past work for what is worth recording in the context repo.
package learn

import (
	"bytes"
	"cmp"
	"errors"
	"io/fs"
	"slices"
	"strings"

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
}

// Scan answers which commands past sessions and shell history ran against the outside world, without
// any that seems to carry a secret.
func Scan(req model.ScanRequest) (model.ScanAnswer, error) {
	sources := req.Sources
	if len(sources) == 0 {
		sources = model.ScanSources
	}
	files, err := history.Files(shared.HomeDir(), sources)
	if err != nil {
		return model.ScanAnswer{}, err
	}
	c := &collector{secret: map[string]bool{}, found: map[string]*model.ScanCommand{}, match: req.Match,
		calls: map[string]bool{}, yielded: map[string]bool{}}
	for _, file := range files {
		c.source = file.Source
		var session history.Session
		read := func(line []byte) { c.transcript(&session, line) }
		var shell shellLines
		if file.Source == model.SourceShell {
			read = func(line []byte) { shell.add(line, c.text) }
		}
		skipped, err := history.EachLine(file.Path, read)
		if err != nil && !errors.Is(err, fs.ErrNotExist) {
			return model.ScanAnswer{}, err
		}
		shell.flush(c.text)
		c.answer.SkippedLines += skipped
	}
	// A format that changed must not read as a history with nothing in it.
	for _, source := range sources {
		if source != model.SourceShell && !c.yielded[source] &&
			slices.ContainsFunc(files, func(f history.File) bool { return f.Source == source }) {
			c.answer.Unrecognized = append(c.answer.Unrecognized, source)
		}
	}
	return c.result(), nil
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
		if call.ID != "" {
			id := c.source + "\x00" + call.ID
			if c.calls[id] {
				continue
			}
			c.calls[id] = true
		}
		c.text(call.Command)
	}
}

func (c *collector) text(text string) { eachCommand(text, c.add) }

func (c *collector) add(whole, command string) {
	secret, checked := c.secret[whole]
	if !checked {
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
	found := c.found[command]
	if found == nil {
		// A copy: the command is a part of what may be a very long string.
		command = strings.Clone(command)
		found = &model.ScanCommand{Command: command}
		c.found[command] = found
	}
	found.Count++
	if !slices.Contains(found.Sources, c.source) {
		found.Sources = append(found.Sources, c.source)
	}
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
		if len(command.Command) > maxCommandBytes {
			command.Command = strings.ToValidUTF8(command.Command[:maxCommandBytes], "") + "…"
		}
		c.answer.Commands[i] = *command
	}
	return c.answer
}
