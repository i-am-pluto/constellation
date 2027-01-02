package model

type LoadedApp struct {
	App
	File string
}

type Context struct {
	Workspace Workspace
	Apps      []LoadedApp
	Notes     []Note
	Problems  []Problem
}

// The shape of what a context repo holds. JSON tags are what `cstl` prints and stores in its index.

type Evidence struct {
	Repo string `json:"repo" yaml:"repo"`
	Path string `json:"path" yaml:"path"`
	Line *int   `json:"line,omitempty" yaml:"line,omitempty"`
	// Text is part of the cited line, by which `check` notices that the line moved or changed.
	Text string `json:"text,omitempty" yaml:"text,omitempty"`
}

// Same says whether both point at the same place; the text is not part of it.
func (e Evidence) Same(other Evidence) bool {
	sameLine := e.Line == other.Line || (e.Line != nil && other.Line != nil && *e.Line == *other.Line)
	return e.Repo == other.Repo && e.Path == other.Path && sameLine
}

// Origin is who claimed something, whether it still holds, and what backs it.
type Origin struct {
	By     string `json:"by" yaml:"by"`
	Status string `json:"status,omitempty" yaml:"status"`
	// Checked is the day it was last seen to hold, as YYYY-MM-DD.
	Checked    string     `json:"checked,omitempty" yaml:"checked,omitempty"`
	Evidence   []Evidence `json:"evidence,omitempty" yaml:"evidence,omitempty"`
	Confidence *float64   `json:"confidence,omitempty" yaml:"confidence,omitempty"`
}

// Entry is one `{ do, skill|agent|plugin, when }` line: the field of its kind holds the name.
type Entry struct {
	Do     string `json:"do" yaml:"do"`
	Skill  string `json:"skill,omitempty" yaml:"skill,omitempty"`
	Agent  string `json:"agent,omitempty" yaml:"agent,omitempty"`
	Plugin string `json:"plugin,omitempty" yaml:"plugin,omitempty"`
	When   string `json:"when" yaml:"when"`
	// Repo is the code repo that keeps a skill itself, so that it is not copied into the context. Skills only.
	Repo string `json:"repo,omitempty" yaml:"repo,omitempty"`
}

// NewEntry names the item in the field of its kind.
func NewEntry(kind, do, name, when string) Entry {
	e := Entry{Do: do, When: when}
	switch kind {
	case "skill":
		e.Skill = name
	case "agent":
		e.Agent = name
	case "plugin":
		e.Plugin = name
	}
	return e
}

func (e Entry) Name(kind string) string {
	switch kind {
	case "skill":
		return e.Skill
	case "agent":
		return e.Agent
	}
	return e.Plugin
}

// Key is what makes two entries of one kind the same: where the item is kept, its name and the job.
func (e Entry) Key(kind string) [3]string { return [3]string{e.Repo, e.Name(kind), e.Do} }

// Attachments is what an edge, connector or role lists. Agents and Plugins are absent when empty.
type Attachments struct {
	Skills  []Entry `json:"skills,omitempty" yaml:"skills,omitempty"`
	Agents  []Entry `json:"agents,omitempty" yaml:"agents,omitempty"`
	Plugins []Entry `json:"plugins,omitempty" yaml:"plugins,omitempty"`
}

// List is the list of one kind, for reading or changing.
func (a *Attachments) List(kind string) *[]Entry {
	switch kind {
	case "skill":
		return &a.Skills
	case "agent":
		return &a.Agents
	}
	return &a.Plugins
}

type Link struct {
	To   string `json:"to"`
	Type string `json:"type"`
	Origin
	Attachments
	Via string `json:"via,omitempty"`
	Call
}

// Call is how to reach the other end of a link, written as on a connection.
type Call struct {
	Info             any      `json:"info,omitempty"`
	Auth             string   `json:"auth,omitempty"`
	ReadOnlyCommands []string `json:"read_only_commands,omitempty"`
}

type Connection struct {
	Role      string `json:"role"`
	Connector string `json:"connector"`
	Origin
	ReadOnlyCommands []string `json:"read_only_commands,omitempty"`
	Attachments
	Kind string `json:"kind,omitempty"`
	Info any    `json:"info,omitempty"`
	Auth string `json:"auth,omitempty"`
	On   string `json:"on,omitempty"`
	// Where narrows the app's placement for this connection's commands.
	Where map[string][]string `json:"where,omitempty"`
}

type Fact struct {
	Fact string `json:"fact"`
	Origin
}

type Doc struct {
	Title string `json:"title"`
	URL   string `json:"url,omitempty"`
	Path  string `json:"path,omitempty"`
}

type App struct {
	Name        string           `json:"name"`
	Aliases     []string         `json:"aliases,omitempty"`
	Owners      []string         `json:"owners,omitempty"`
	Docs        []Doc            `json:"docs,omitempty"`
	Deployments []map[string]any `json:"deployments,omitempty"`
	Links       []Link           `json:"links,omitempty"`
	Connections []Connection     `json:"connections,omitempty"`
	Facts       []Fact           `json:"facts,omitempty"`
	Body        string           `json:"body,omitempty"`
	Repo        string           `json:"repo,omitempty"`
	Path        *string          `json:"path,omitempty"`
	Description string           `json:"description,omitempty"`
	// NotApplicable is why a role does not apply here, keyed by role.
	NotApplicable map[string]string `json:"not_applicable,omitempty"`
	// Placement is where it runs in the environment.
	Placement *Placement `json:"placement,omitempty"`
}

// RecordedRoles is the roles the app's own entries record: its connections, and `docs` and `runtime`
// for its docs and deployments. A role may be listed more than once.
func (a App) RecordedRoles() []string {
	roles := make([]string, 0, len(a.Connections)+2)
	for _, c := range a.Connections {
		roles = append(roles, c.Role)
	}
	if len(a.Docs) > 0 {
		roles = append(roles, DocsRole)
	}
	if len(a.Deployments) > 0 {
		roles = append(roles, RuntimeRole)
	}
	return roles
}

// Role is what a connection is for, such as `logs`. Its skills say what the role means and how to work with it.
type Role struct {
	Name        string `json:"name"`
	Description string `json:"description,omitempty"`
	// Expected says every app should record this role, or why it does not apply.
	Expected bool `json:"expected,omitempty"`
	Attachments
}

// BoardStatus is a board column. Their order is the board's; the first one takes new tasks.
type BoardStatus struct {
	Name   string `json:"name"`
	Closed bool   `json:"closed"`
}

// Connector is a tool a connection names; what it lists applies to every edge that uses it.
type Connector struct {
	Details map[string]any
	Attachments
}

type RepoRef struct{ Path, URL string }

type Workspace struct {
	Team     string
	Statuses []BoardStatus // nil when not defined
	Roles    []Role        // nil when not defined
	Repos    map[string]RepoRef
	// RepoKeys keeps the order repos are written in.
	RepoKeys   []string
	Connectors map[string]Connector
	Parties    map[string]map[string]any
}

type Note struct{ Kind, File, Title, Body string }

// Problem is what `check` reports; Code names the kinds a program can act on.
type Problem struct {
	Code    string `json:"code,omitempty"`
	File    string `json:"file"`
	Message string `json:"message"`
}
