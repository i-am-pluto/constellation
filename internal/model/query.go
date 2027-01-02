package model

type AppSummary struct {
	Name        string   `json:"name"`
	Description string   `json:"description,omitempty"`
	Owners      []string `json:"owners,omitempty"`
}

type AppList struct {
	Apps     []AppSummary `json:"apps"`
	Warnings []string     `json:"warnings,omitempty"`
}

// AppView is an app as answered: links and connections as `how` gives them, the other fields as written.
type AppView struct {
	App
	Links       []Match `json:"links,omitempty"`
	Connections []Match `json:"connections,omitempty"`
	// NotRecorded is the expected roles, and `owners`, that nobody has recorded yet.
	NotRecorded []string `json:"not_recorded,omitempty"`
	// Unchecked is the expected roles with a command that nobody has run successfully yet.
	Unchecked []string `json:"unchecked,omitempty"`
	// Body is only there when asked for.
	Body string `json:"body,omitempty"`
	// HasBody says the file has text that was left out, so that it can be asked for.
	HasBody bool `json:"has_body,omitempty"`
}

type AppAnswer struct {
	Found    bool              `json:"found"`
	App      AppView           `json:"app"`
	Warnings []string          `json:"warnings,omitempty"`
	Repos    map[string]string `json:"repos,omitempty"`
	Coverage *Coverage         `json:"coverage"`
}

type Here struct {
	Context  string   `json:"context"`
	App      *string  `json:"app"`
	Repo     *string  `json:"repo"`
	Warnings []string `json:"warnings,omitempty"`
}

type HowEntry struct {
	LocatedEntry
	// ListedOn is what lists it: the app's own link or connection, the connector or the role.
	ListedOn string `json:"listed_on"`
}

// Where an entry is listed, and where a link was found.
const (
	ListedOnApp       = "app"
	ListedOnConnector = "connector"
	ListedOnRole      = "role"

	FoundInContext = "context"
	FoundInCode    = "code"
)

type HowLists struct {
	Skills  []HowEntry `json:"skills,omitempty"`
	Agents  []HowEntry `json:"agents,omitempty"`
	Plugins []HowEntry `json:"plugins,omitempty"`
}

// Match is one connection or link behind a role or a linked app, with the skills to read first.
// Its status is left out when current.
type Match struct {
	// Connection matches.
	Role      string `json:"role,omitempty"`
	Connector string `json:"connector,omitempty"`
	// Link matches.
	From    string `json:"from,omitempty"`
	To      string `json:"to,omitempty"`
	FoundIn string `json:"found_in,omitempty"`
	Type    string `json:"type,omitempty"`
	Origin
	ReadOnlyCommands []string       `json:"read_only_commands,omitempty"`
	Kind             string         `json:"kind,omitempty"`
	Info             any            `json:"info,omitempty"`
	Auth             string         `json:"auth,omitempty"`
	On               string         `json:"on,omitempty"`
	RoleDescription  string         `json:"role_description,omitempty"`
	ConnectorInfo    map[string]any `json:"connector_info,omitempty"`
	Via              string         `json:"via,omitempty"`
	HowLists
	// Where narrows the app's placement for this connection's commands.
	Where map[string][]string `json:"where,omitempty"`
}

type How struct {
	Found       bool    `json:"found"`
	App         string  `json:"app"`
	Asked       string  `json:"asked"`
	Connections []Match `json:"connections,omitempty"`
	Links       []Match `json:"links,omitempty"`
	// Docs and Deployments are the app's own fields, which answer `docs` and `runtime` without a connection.
	Docs        []Doc            `json:"docs,omitempty"`
	Deployments []map[string]any `json:"deployments,omitempty"`
	// Placement answers `runtime` too, each entry with the targets it selects.
	Placement *Placement        `json:"placement,omitempty"`
	Warnings  []string          `json:"warnings,omitempty"`
	Repos     map[string]string `json:"repos,omitempty"`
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
	ReasonUnknownTask     = "unknown_task"
	ReasonNotApplicable   = "not_applicable"
	ReasonNoEnvironment   = "no_environment"
)

// NoMatch is an app that was found, with nothing recorded for what was asked of it.
type NoMatch struct {
	Found  bool   `json:"found"`
	App    string `json:"app"`
	Asked  string `json:"asked"`
	Reason string `json:"reason"`
	// Why is what the app says about a role that does not apply to it.
	Why string `json:"why,omitempty"`
	// File is the broken one, when that is the reason.
	File        string   `json:"file,omitempty"`
	Suggestions []string `json:"suggestions,omitempty"`
	// RecordedFor is the apps that do have the role.
	RecordedFor []string `json:"recorded_for,omitempty"`
	// AppDir is where to look for the answer and RecordIn the file to add it to.
	AppDir        string   `json:"app_dir,omitempty"`
	RecordIn      string   `json:"record_in,omitempty"`
	RecordedRoles []string `json:"recorded_roles,omitempty"`
	LinkedApps    []string `json:"linked_apps,omitempty"`
	Warnings      []string `json:"warnings,omitempty"`
	// Coverage is set when what was asked for is another app.
	Coverage *Coverage `json:"coverage,omitempty"`
}

// LinkRow is one link between two apps, written in a file or found in the code.
type LinkRow struct {
	From    string `json:"from"`
	To      string `json:"to"`
	FoundIn string `json:"found_in"`
	Type    string `json:"type"`
	Origin
	Attachments
	Via string `json:"via,omitempty"`
	// Where is the connection's, when the row stands for one.
	Where map[string][]string `json:"where,omitempty"`
	Call
	// Connection is set when the row stands for one, so `how` can say all that the connection does.
	Connection *Connection `json:"-"`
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
	Found    bool              `json:"found"`
	App      string            `json:"app"`
	Links    []LinkRow         `json:"links"`
	Warnings []string          `json:"warnings,omitempty"`
	Repos    map[string]string `json:"repos,omitempty"`
	// Coverage is here because an empty list does not mean there are no links.
	Coverage *Coverage `json:"coverage"`
}

type NotFound struct {
	Found  bool   `json:"found"`
	Asked  string `json:"asked"`
	Reason string `json:"reason"`
	File   string `json:"file,omitempty"`
	// Apps is every app, when there is nothing closer to suggest.
	Suggestions []string `json:"suggestions,omitempty"`
	Apps        []string `json:"apps,omitempty"`
	Warnings    []string `json:"warnings,omitempty"`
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
	Warnings  []string `json:"warnings,omitempty"`
}
