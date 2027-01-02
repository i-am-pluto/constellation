package model

type Agent struct {
	Description, Body string
	// Settings per harness, in the order written.
	Settings map[string][]Field
}

type PublishedPlugin struct{ Source, Marketplace string }

// Item is one stored skill, agent or plugin; Path is the file that defines it.
type Item struct {
	Kind, Path string
	Published  bool
	// Text is the file of an item that ships with cstl, which has no Path.
	Text []byte
}

type ListedItem struct {
	Name        string `json:"name"`
	Path        string `json:"path,omitempty"`
	Description string `json:"description,omitempty"`
	Source      string `json:"source,omitempty"`
	Marketplace string `json:"marketplace,omitempty"`
	Error       string `json:"error,omitempty"`
}

// LocatedEntry is an entry with where its file is, or that there is none.
type LocatedEntry struct {
	Entry
	Path    string `json:"path,omitempty"`
	Missing bool   `json:"missing,omitempty"`
}

// Field is one key of a YAML mapping, in the order it was written.
type Field struct {
	Key   string
	Value any
}
