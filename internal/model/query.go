package model

type AppSummary struct {
	Name        string   `json:"name"`
	Description string   `json:"description,omitempty"`
	Owners      []string `json:"owners"`
}

type AppList struct {
	Apps  []AppSummary `json:"apps"`
	Notes []string     `json:"notes"`
}

// AppView is an app as answered: links and connections as `how` gives them, the other fields as written.
type AppView struct {
	App
	Links       []Match `json:"links"`
	Connections []Match `json:"connections"`
	// Body is only there when asked for.
	Body string `json:"body,omitempty"`
}

type AppAnswer struct {
	Found    bool              `json:"found"`
	App      AppView           `json:"app"`
	Notes    []string          `json:"notes"`
	Repos    map[string]string `json:"repos"`
	Coverage *Coverage         `json:"coverage"`
}

type Here struct {
	Context string   `json:"context"`
	App     *string  `json:"app"`
	Repo    *string  `json:"repo"`
	Notes   []string `json:"notes"`
}

type HowEntry struct {
	LocatedEntry
	Source string `json:"source"`
}

type HowLists struct {
	Skills  []HowEntry `json:"skills"`
	Agents  []HowEntry `json:"agents,omitempty"`
	Plugins []HowEntry `json:"plugins,omitempty"`
}

// Match is one edge behind a role or a linked app, with the skills to read first.
type Match struct {
	Edge string `json:"edge"`
	// Connection matches.
	Role string `json:"role,omitempty"`
	Use  string `json:"use,omitempty"`
	// Link matches.
	From    string `json:"from,omitempty"`
	To      string `json:"to,omitempty"`
	FoundIn string `json:"origin,omitempty"`
	Type    string `json:"type,omitempty"`
	Origin
	Read            []string       `json:"read,omitzero"`
	Kind            string         `json:"kind,omitempty"`
	Info            any            `json:"info,omitempty"`
	Auth            string         `json:"auth,omitempty"`
	On              string         `json:"on,omitempty"`
	RoleDescription string         `json:"role_description,omitempty"`
	Connector       map[string]any `json:"connector,omitempty"`
	Via             string         `json:"via,omitempty"`
	HowLists
}

type How struct {
	Found   bool              `json:"found"`
	App     string            `json:"app"`
	Asked   string            `json:"asked"`
	Matches []Match           `json:"matches"`
	Notes   []string          `json:"notes"`
	Repos   map[string]string `json:"repos"`
	// Coverage is set when what was asked for is another app.
	Coverage *Coverage `json:"coverage,omitempty"`
}

// Why a question found nothing.
const (
	ReasonUnknownApp      = "unknown_app"
	ReasonFileBroken      = "file_broken"
	ReasonRoleNotRecorded = "role_not_recorded"
	ReasonAppNotLinked    = "app_not_linked"
	ReasonUnknownTarget   = "unknown_target"
)

// NoMatch is an app that was found, with nothing recorded for what was asked of it.
type NoMatch struct {
	Found  bool   `json:"found"`
	App    string `json:"app"`
	Asked  string `json:"asked"`
	Reason string `json:"reason"`
	// File is the broken one, when that is the reason.
	File        string   `json:"file,omitempty"`
	Suggestions []string `json:"suggestions,omitempty"`
	// RecordedFor is the apps that do have the role.
	RecordedFor []string `json:"recorded_for,omitempty"`
	// AppDir is where to look for the answer and RecordIn the file to add it to.
	AppDir   string   `json:"app_dir,omitempty"`
	RecordIn string   `json:"record_in,omitempty"`
	Roles    []string `json:"roles"`
	Links    []string `json:"links"`
	Notes    []string `json:"notes"`
	// Coverage is set when what was asked for is another app.
	Coverage *Coverage `json:"coverage,omitempty"`
}

// LinkRow is one link between two apps, written in a file or found in the code.
type LinkRow struct {
	From    string `json:"from"`
	To      string `json:"to"`
	FoundIn string `json:"origin"`
	Type    string `json:"type"`
	Origin
	Attachments
	Via string `json:"via,omitempty"`
	Call
}

// Coverage says how far the links of an answer can be trusted to be all of them: what was found in code.
type Coverage struct {
	Graph      string   `json:"graph"`
	IndexedAt  string   `json:"indexed_at,omitempty"`
	StaleRepos []string `json:"stale_repos,omitempty"`
}

const (
	GraphNever = "never"
	GraphStale = "stale"
	GraphFresh = "fresh"
)

type LinkAnswer struct {
	Found bool              `json:"found"`
	App   string            `json:"app"`
	Links []LinkRow         `json:"links"`
	Notes []string          `json:"notes"`
	Repos map[string]string `json:"repos"`
	// Coverage is here because an empty list does not mean there are no links.
	Coverage *Coverage `json:"coverage"`
}

type NotFound struct {
	Found  bool   `json:"found"`
	Asked  string `json:"asked"`
	Reason string `json:"reason"`
	File   string `json:"file,omitempty"`
	// Apps is every app, when there is nothing closer to suggest.
	Suggestions []string `json:"suggestions"`
	Apps        []string `json:"apps,omitempty"`
	Notes       []string `json:"notes"`
}

type Hit struct {
	Kind string `json:"kind"`
	Ref  string `json:"ref"`
	// ID is what `task` takes, on task hits.
	ID      string `json:"id,omitempty"`
	Title   string `json:"title"`
	Snippet string `json:"snippet"`
	Path    string `json:"path,omitempty"`
}

type SearchAnswer struct {
	Hits []Hit `json:"hits"`
	// Truncated says more documents matched than are listed.
	Truncated bool     `json:"truncated"`
	Notes     []string `json:"notes"`
}
