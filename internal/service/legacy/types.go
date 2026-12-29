package legacy

import (
	"constellation/internal/model"
)

// dump is the previous graph. Records stay maps: whatever columns they have must survive the export.
type dump struct {
	nodes, edges, edgeTypes []map[string]any
}

type counts struct {
	Written    int `json:"written"`
	Unmapped   int `json:"unmapped"`
	Tombstoned int `json:"tombstoned"`
	Redacted   int `json:"redacted"`
}

type result struct {
	counts
	// Kept: some may be written by hand. The rest describe what is gone and should be removed by a person.
	Leftover []string `json:"leftover,omitempty"`
}

// fileSet is the files to write, keyed by relative path, in the order they were rendered.
type fileSet struct {
	names   []string
	content map[string]string
}

// record is a node or an edge, redacted.
type record map[string]any

type cleaner struct{ redacted int }

// ordered is a map that is read back in the order its keys were first set.
type ordered[T any] struct {
	keys []string
	byID map[string]T
}

type appEntry struct {
	name, repo                            string
	aliases, owners                       []string
	docs, deployments, links, connections []any
	legacy                                []string
	// props is what the app node had besides its aliases.
	props map[string]any
	// leftovers is the details with no field of their own, by group; they end up in the app file's body.
	leftovers ordered[*ordered[object]]
}

// section is one entry of a workspace.yml map.
type section struct {
	slug  string
	entry object
}

type taskEntry struct {
	slug         string
	node         record
	apps, legacy []string
}

type deploymentOf struct {
	app  *appEntry
	name string
}

// subject is an app an edge is about, and what the fact hangs on when that is not the app itself.
type subject struct {
	app *appEntry
	on  string
}

type exportState struct {
	nodesByID map[string]record
	// written is the records that made it into a file; the rest are listed in `unmapped.yml`.
	written                    map[uintptr]bool
	apps                       ordered[*appEntry]
	repos, connectors, parties ordered[section]
	tasks                      ordered[*taskEntry]
	appsOfRepo                 map[string][]*appEntry
	appsOfDeployment           map[string][]deploymentOf
}

// object is a mapping that keeps the order its keys were set in.
type object []model.Field

// slugger gives file-safe names, unique within their group.
type slugger map[[2]string]bool
