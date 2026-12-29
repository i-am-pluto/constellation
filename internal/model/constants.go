package model

import (
	"regexp"
)

// Version is the release of the program; Schema changes when an answer or a file format does.
const (
	Version = "2.0.0"
	Schema  = 2
)

const (
	EnvContext    = "CSTL_CONTEXT"
	EnvDatabase   = "CSTL_DB"
	EnvGraphBin   = "CSTL_CBM_BIN"
	WorkspaceFile = "workspace.yml"
	// LockFile is what writers hold while they change the context repo; git ignores it.
	LockFile = ".cstl.lock"
	// EmptyWorkspace is what `init` writes.
	EmptyWorkspace = "repos: {}\n"
	AppsDir        = "apps"
	DecisionsDir   = "decisions"
	TasksDir       = "tasks"
	MarkdownExt    = ".md"
	SkillsDir      = "skills"
	SkillFile      = "SKILL.md"
	AgentsDir      = "agents"
	PluginsDir     = "plugins"
	// PluginManifest makes a folder under `plugins/` a plugin stored here; `plugin.yml` one published elsewhere.
	PluginManifest      = ".claude-plugin/plugin.json"
	PublishedPluginFile = "plugin.yml"
	DefaultLinkType     = "calls"
	// AllStatuses is reserved: `tasks --status all` means every column.
	AllStatuses = "all"
)

var ContextSubdirs = []string{AppsDir, DecisionsDir, TasksDir}

// Kinds is what a context repo can hand to an agent; Harnesses is where it can be installed.
var (
	Kinds     = []string{"skill", "agent", "plugin"}
	Harnesses = []string{"claude", "omp"}
)

// NamePattern is for app, skill, agent and plugin names: safe as a file or directory name.
var NamePattern = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*$`)

var (
	Authors         = []string{"person", "scanner", "agent"}
	ClaimStatuses   = []string{"current", "stale", "disputed"}
	ConnectionKinds = []string{"mcp", "cli", "http", "files"}
)

// DefaultStatuses is the board a workspace has until it defines its own `statuses`.
var DefaultStatuses = []BoardStatus{
	{Name: "todo"}, {Name: "in_progress"}, {Name: "review"},
	{Name: "done", Closed: true}, {Name: "rejected", Closed: true},
}

// DefaultRoles is what a connection can be for, until a workspace defines its own `roles`.
var DefaultRoles = []Role{
	role("logs", "where the logs are searched"),
	role("metrics", "dashboards and time series"),
	role("traces", "request traces"),
	role("alerts", "where alerts come from"),
	role("runtime", "what is running, and where"),
	role("database", "where the data is kept"),
	role("docs", "documentation and runbooks"),
	role("tracking", "issues and tickets"),
	role("comms", "chat and notifications"),
	role("cost", "spend"),
	role("source", "code hosting and CI"),
	role("directory", "where the app is catalogued"),
}

func role(name, description string) Role {
	return Role{Name: name, Description: description, Attachments: Attachments{Skills: []Entry{}}}
}
