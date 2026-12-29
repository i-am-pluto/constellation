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
