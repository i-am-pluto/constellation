package model

type RawLink struct {
	Relation, FromProject, FromPath string
	FromLine                        int // 0 when unknown
	ToProject, ToPath, Route        string
}

type RepoFailure struct {
	Repo  string `json:"repo"`
	Error string `json:"error"`
}

type GraphResult struct {
	Indexed []string      `json:"indexed"`
	Failed  []RepoFailure `json:"failed,omitempty"`
	Links   int           `json:"links"`
}

// GraphLink is who-calls-whom as found in the code.
type GraphLink struct {
	Src, Dst, Type, Via string
	Evidence            []Evidence
}

type IndexCounts struct {
	Apps     int `json:"apps"`
	Links    int `json:"links"`
	Problems int `json:"problems"`
}

// GraphStatus is what `graph status` answers.
type GraphStatus struct {
	Version        *string `json:"version"`
	Error          string  `json:"error,omitempty"`
	GraphIndexedAt *string `json:"graph_indexed_at"`
	Links          int     `json:"links"`
}

// GraphView is who calls whom, drawn as a graph: one edge for each pair of apps.
type GraphView struct {
	Nodes []GraphNode `json:"nodes"`
	Edges []GraphEdge `json:"edges"`
	Hubs  []GraphHub  `json:"hubs,omitempty"`
	// Warnings and Coverage are here because a missing edge does not mean there is no call.
	Warnings []string  `json:"warnings,omitempty"`
	Coverage *Coverage `json:"coverage"`
}

// GraphNode is an app or what a link points at, with what keeps it from being fully known.
type GraphNode struct {
	Name string `json:"name"`
	// Missing is a link end that has no app file.
	Missing bool `json:"missing"`
	// External is an app with no `repo`: its code is not the team's.
	External    bool     `json:"external"`
	NotRecorded []string `json:"not_recorded,omitempty"`
	// Placement is where it runs, as the app records it.
	Placement *Placement `json:"placement,omitempty"`
}

// GraphEdge is every link from one app to another, so that a pair is drawn once.
type GraphEdge struct {
	From    string   `json:"from"`
	To      string   `json:"to"`
	Types   []string `json:"types"`
	FoundIn []string `json:"found_in"`
	Via     []string `json:"via,omitempty"`
	// Guessed says no link behind the edge is one to rely on.
	Guessed bool `json:"guessed"`
	// Stale says something behind the edge may no longer hold.
	Stale bool `json:"stale"`
}

// GraphHub stands for the many edges of one app in one direction, which would hide all the others.
type GraphHub struct {
	App string `json:"app"`
	// Direction is "out" when the app calls Apps, "in" when they call it.
	Direction string   `json:"direction"`
	Apps      []string `json:"apps"`
}
