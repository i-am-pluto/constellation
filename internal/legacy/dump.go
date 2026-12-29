package legacy

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// dump is the previous graph. Records stay maps: whatever columns they have must survive the export.
type dump struct {
	nodes, edges, edgeTypes []map[string]any
}

const dumpSQL = `SELECT json_build_object(
  'nodes', (SELECT coalesce(json_agg(n ORDER BY n.id), '[]') FROM nodes n),
  'edges', (SELECT coalesce(json_agg(e ORDER BY e.id), '[]') FROM edges e),
  'edge_types', (SELECT coalesce(json_agg(t ORDER BY t.name), '[]') FROM edge_types t))`

const dumpTimeout = 60 * time.Second

var containerName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]*$`)

func readRecords(value any) ([]map[string]any, bool) {
	list, ok := value.([]any)
	if !ok {
		return nil, false
	}
	records := make([]map[string]any, len(list))
	for i, item := range list {
		if records[i], ok = item.(map[string]any); !ok {
			return nil, false
		}
	}
	return records, true
}

// parseDump reads the JSON of a dump. Errors never quote the input: it may hold secrets.
func parseDump(text []byte) (dump, error) {
	var top map[string]any
	if json.Unmarshal(text, &top) == nil {
		nodes, okNodes := readRecords(top["nodes"])
		edges, okEdges := readRecords(top["edges"])
		types, okTypes := readRecords(top["edge_types"])
		if okNodes && okEdges && okTypes {
			return dump{nodes, edges, types}, nil
		}
	}
	return dump{}, errors.New("not a graph dump: expected JSON with nodes, edges and edge_types")
}

func readInput(file string) (dump, error) {
	text, err := os.ReadFile(file)
	if errors.Is(err, fs.ErrNotExist) {
		return dump{}, fmt.Errorf("ENOENT: no such file or directory, open '%s'", file)
	}
	if err != nil {
		return dump{}, err
	}
	return parseDump(text)
}

func readContainer(container string) (dump, error) {
	if !containerName.MatchString(container) {
		return dump{}, errors.New("invalid container name")
	}
	ctx, cancel := context.WithTimeout(context.Background(), dumpTimeout)
	defer cancel()
	var stdout, stderr bytes.Buffer
	command := exec.CommandContext(ctx, "docker", "exec", container,
		"psql", "-U", "constellation", "-d", "constellation", "-At", "-c", dumpSQL)
	command.Stdout, command.Stderr = &stdout, &stderr
	command.WaitDelay = time.Second
	if err := command.Run(); err != nil {
		why, _, _ := strings.Cut(strings.TrimSpace(stderr.String()), "\n")
		var exit *exec.ExitError
		switch {
		case why != "":
		case ctx.Err() != nil:
			why = "timed out"
		case errors.As(err, &exit):
			why = strconv.Itoa(exit.ExitCode())
		case errors.Is(err, exec.ErrNotFound):
			why = "ENOENT"
		default:
			why = err.Error()
		}
		return dump{}, fmt.Errorf("cannot read the graph from container %s: %s", container, why)
	}
	return parseDump(stdout.Bytes())
}
