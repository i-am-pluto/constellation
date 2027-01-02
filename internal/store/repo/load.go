package repo

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// ReadWorkspace fails on a broken workspace.yml: guessing its lists could misfile what is written.
func ReadWorkspace(contextDir string) (model.Workspace, error) {
	text, err := ReadStored(contextDir, model.WorkspaceFile)
	if err != nil {
		return model.Workspace{}, model.Errorf(model.CodeInvalidFile, "%s: %v", model.WorkspaceFile, err)
	}
	ws, err := ParseWorkspace(string(text))
	if err != nil {
		return model.Workspace{}, model.Errorf(model.CodeInvalidFile, "%s: %v", model.WorkspaceFile, err)
	}
	return ws, nil
}

// TryReadWorkspace is nil when workspace.yml cannot be read: `cstl check` says why.
func TryReadWorkspace(contextDir string) *model.Workspace {
	ws, err := ReadWorkspace(contextDir)
	if err != nil {
		return nil
	}
	return &ws
}

// RepoDirs maps a repo key to its absolute directory.
func RepoDirs(contextDir string) map[string]string {
	dirs := map[string]string{}
	if ws := TryReadWorkspace(contextDir); ws != nil {
		for key, r := range ws.Repos {
			if r.Path != "" {
				dirs[key] = ResolveRepoPath(contextDir, r.Path)
			}
		}
	}
	return dirs
}

// ConnectionRoles is the workspace's roles, or the default ones.
func ConnectionRoles(ws model.Workspace) []model.Role {
	if ws.Roles != nil {
		return ws.Roles
	}
	return slices.Clone(model.DefaultRoles)
}

func BoardStatuses(ws model.Workspace) []model.BoardStatus {
	if ws.Statuses != nil {
		return ws.Statuses
	}
	return slices.Clone(model.DefaultStatuses)
}

func statusNames(statuses []model.BoardStatus) []string {
	names := make([]string, len(statuses))
	for i, s := range statuses {
		names[i] = s.Name
	}
	return names
}

// Load reads a whole context repo. A file that cannot be read or parsed becomes a problem; the rest still load.
func Load(contextDir string) (model.Context, error) {
	l := &loader{dir: contextDir, ctx: model.Context{
		Workspace: model.Workspace{Repos: map[string]model.RepoRef{}, Connectors: map[string]model.Connector{}},
		Apps:      []model.LoadedApp{}, Notes: []model.Note{}, Problems: []model.Problem{},
	}}
	l.loadWorkspace()
	for _, load := range []func() error{l.loadApps, l.loadDecisions, l.loadTasks, l.loadEnvironment} {
		if err := load(); err != nil {
			return l.ctx, err
		}
	}
	l.reportUnknownRoles()
	return l.ctx, nil
}

func (l *loader) report(file, message string) {
	l.ctx.Problems = append(l.ctx.Problems, model.Problem{File: file, Message: message})
}

// read parses one file, turning a failure into a problem.
func (l *loader) read(file string, parse func(string) error) {
	text, err := ReadStored(l.dir, file)
	if errors.Is(err, fs.ErrNotExist) {
		err = errors.New("not found")
	} else if err == nil {
		err = parse(string(text))
	}
	if err != nil {
		l.report(file, err.Error())
	}
}

func (l *loader) readEach(subdir string, parse func(file, text string) error) error {
	files, err := ListContextMarkdown(l.dir, subdir)
	if errors.Is(err, ErrLink) {
		l.report(subdir, ErrLink.Error())
		return nil
	}
	for _, file := range files {
		l.read(file, func(text string) error { return parse(file, text) })
	}
	return err
}

func (l *loader) loadWorkspace() {
	l.read(model.WorkspaceFile, func(text string) error {
		ws, err := ParseWorkspace(text)
		if err == nil {
			l.ctx.Workspace, l.hasWorkspace = ws, true
		}
		return err
	})
}

func (l *loader) loadApps() error {
	return l.readEach(model.AppsDir, func(file, text string) error {
		app, err := ParseApp(file, text)
		if err == nil {
			l.ctx.Apps = append(l.ctx.Apps, model.LoadedApp{App: app, File: file})
		}
		return err
	})
}

func (l *loader) loadDecisions() error {
	return l.readEach(model.DecisionsDir, func(file, text string) error {
		data, _, body, err := frontmatter(text)
		if err == nil {
			l.ctx.Notes = append(l.ctx.Notes, model.Note{Kind: "decision", File: file, Title: noteTitle(file, data, body), Body: body})
		}
		return err
	})
}

func (l *loader) loadTasks() error {
	return l.readEach(model.TasksDir, func(file, text string) error {
		task, _, err := ParseTask(file, text)
		if err == nil {
			l.checkColumn(file, task.Status)
			l.ctx.Notes = append(l.ctx.Notes, model.Note{Kind: "task", File: file, Title: task.Title, Body: task.Body})
		}
		return err
	})
}

// loadEnvironment reports a broken environment.md and makes a readable one searchable.
func (l *loader) loadEnvironment() error {
	text, err := ReadStored(l.dir, model.EnvironmentFile)
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	var env model.Environment
	if err == nil {
		env, err = ParseEnvironment(string(text))
	}
	if err != nil {
		l.report(model.EnvironmentFile, err.Error())
		return nil
	}
	l.ctx.Notes = append(l.ctx.Notes, model.Note{Kind: "environment", File: model.EnvironmentFile, Title: "environment", Body: env.Body + "\n" + RedactedJSON(env)})
	return nil
}

// RedactedJSON is the value as text without its secrets. It is turned into plain maps and lists first,
// which is what redaction walks.
func RedactedJSON(value any) string {
	encoded, err := json.Marshal(value)
	var plain any
	if err != nil || json.Unmarshal(encoded, &plain) != nil {
		return ""
	}
	// The body is indexed as written; only the fields are walked here.
	if m, ok := plain.(map[string]any); ok {
		delete(m, "body")
	}
	encoded, _ = json.Marshal(shared.RedactValue(plain))
	return string(encoded)
}

// checkColumn reports but keeps the task searchable: the column may have been removed by someone else.
func (l *loader) checkColumn(file, status string) {
	if !l.hasWorkspace || status == "" {
		return
	}
	columns := statusNames(BoardStatuses(l.ctx.Workspace))
	if !slices.Contains(columns, status) {
		l.report(file, "status: must be one of "+strings.Join(columns, ", "))
	}
}

// reportUnknownRoles keeps the app loaded: the role may have been removed by someone else.
func (l *loader) reportUnknownRoles() {
	if !l.hasWorkspace {
		return
	}
	known := map[string]bool{}
	for _, r := range ConnectionRoles(l.ctx.Workspace) {
		known[r.Name] = true
	}
	for _, app := range l.ctx.Apps {
		for i, c := range app.Connections {
			if !known[c.Role] {
				l.report(app.File, fmt.Sprintf("connections[%d].role: not a role; see cstl roles, or add it with cstl role add", i))
			}
		}
		for _, role := range slices.Sorted(maps.Keys(app.NotApplicable)) {
			if !known[role] {
				l.report(app.File, "not_applicable."+role+": not a role; see cstl roles, or add it with cstl role add")
			}
		}
	}
}
