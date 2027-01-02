// Package history finds and streams what agent harnesses and shells recorded of past sessions.
package history

import (
	"bufio"
	"bytes"
	"cmp"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"

	"constellation/internal/model"
)

// maxLine bounds the memory one transcript line can take; longer ones hold pasted files or images.
const maxLine = 8 << 20

// File is one history file, with the source it counts towards.
type File struct{ Source, Path string }

type location struct{ dir, ext string }

// locations follows each harness's own variable for a moved directory, as install does.
func locations(home, source string) []location {
	sessions := func(env, dir, below string) []location {
		return []location{{filepath.Join(cmp.Or(os.Getenv(env), filepath.Join(home, dir)), below), ".jsonl"}}
	}
	switch source {
	case "claude":
		return sessions("CLAUDE_CONFIG_DIR", ".claude", "projects")
	case "codex":
		return sessions("CODEX_HOME", ".codex", "sessions")
	case "omp":
		return sessions("PI_CODING_AGENT_DIR", ".omp/agent", "sessions")
	case "pi":
		return sessions("PI_CODING_AGENT_DIR", ".pi/agent", "sessions")
	case model.SourceShell:
		return []location{{dir: filepath.Join(home, ".bash_history")}, {dir: filepath.Join(home, ".zsh_history")}}
	}
	return nil
}

// Files lists the history files of the sources, each once. A source that was never used has none.
// Links inside a history directory are not followed.
func Files(home string, sources []string) ([]File, error) {
	var files []File
	seen := map[string]bool{}
	for _, source := range sources {
		for _, at := range locations(home, source) {
			root, err := filepath.EvalSymlinks(at.dir)
			if errors.Is(err, fs.ErrNotExist) {
				continue
			} else if err != nil {
				return nil, err
			}
			err = filepath.WalkDir(root, func(path string, entry fs.DirEntry, err error) error {
				// A harness may remove a session while it is being listed.
				if errors.Is(err, fs.ErrNotExist) {
					return nil
				} else if err != nil {
					return err
				}
				if entry.Type().IsRegular() && (at.ext == "" || filepath.Ext(path) == at.ext) && !seen[path] {
					seen[path] = true
					files = append(files, File{Source: source, Path: path})
				}
				return nil
			})
			if err != nil {
				return nil, err
			}
		}
	}
	return files, nil
}

// EachLine calls fn with every line of the file, without its ending, and counts those too long to hold.
// The line is only valid during the call.
func EachLine(path string, fn func([]byte)) (skipped int, err error) {
	file, err := os.Open(path)
	if err != nil {
		return 0, err
	}
	defer file.Close()
	reader := bufio.NewReaderSize(file, 64<<10)
	// long gathers a line that does not fit the reader's buffer.
	var long []byte
	tooLong := false
	for {
		part, err := reader.ReadSlice('\n')
		partial := errors.Is(err, bufio.ErrBufferFull)
		switch {
		case tooLong:
		case len(long)+len(part) > maxLine:
			tooLong, long = true, long[:0]
		case partial || len(long) > 0:
			long = append(long, part...)
		}
		if partial {
			continue
		}
		if err != nil && err != io.EOF {
			return skipped, err
		}
		line := part
		if len(long) > 0 {
			line = long
		}
		if tooLong {
			skipped++
		} else if len(line) > 0 {
			fn(bytes.TrimRight(line, "\r\n"))
		}
		long, tooLong = long[:0], false
		if err == io.EOF {
			return skipped, nil
		}
	}
}
