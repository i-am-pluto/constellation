package repo

import (
	"fmt"
	"maps"
	"path"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// What loads fine but does not do what its author meant. Only `check` looks: nothing here stops a file being read.

const (
	codeUnknownKey        = "unknown_key"
	codeDanglingLink      = "dangling_link"
	codeDuplicateAlias    = "duplicate_alias"
	codeDuplicateRepoPath = "duplicate_repo_path"
	codeUnknownRepo       = "unknown_repo"
	codeUnknownConnector  = "unknown_connector"
	codeDocWithoutTarget  = "doc_without_target"
	codePossibleSecret    = "possible_secret"
	codeRoleAlsoRecorded  = "not_applicable_recorded"
	codeNoEnvironment     = "no_environment"
	codeUnknownLevel      = "unknown_level"
	codeUnmatchedTarget   = "unmatched_target"
	codeDuplicateTarget   = "duplicate_target"
)

// shape is the keys a map may have, each with the shape of its value; "*" stands for any other key.
// A list has the shape of its items. A nil shape is free-form.
type shape map[string]shape

func keys(names ...string) shape {
	s := shape{}
	for _, name := range names {
		s[name] = nil
	}
	return s
}

func (s shape) with(more shape) shape {
	out := maps.Clone(s)
	maps.Copy(out, more)
	return out
}

var (
	attachmentShape = shape{
		"skills": keys("do", "skill", "when", "repo"), "agents": keys("do", "agent", "when"), "plugins": keys("do", "plugin", "when"),
	}
	originShape = keys("by", "status", "checked", "confidence").with(shape{"evidence": keys("repo", "path", "line", "text")})
	linkShape   = originShape.with(attachmentShape).with(keys("to", "type", "via", "info", "auth", "read_only_commands"))
	// `on` says what part of the app a connection is about.
	connectionShape = originShape.with(attachmentShape).with(keys("role", "connector", "kind", "info", "auth", "read_only_commands", "on", "where"))
	placementShape  = keys("by", "checked", "none").with(shape{"evidence": originShape["evidence"], "targets": keys("where", "except", "info"), "lookup": keys("info", "auth", "read_only_commands")})
	// The keys of a target are level names, which `environment` checks.
	environmentShape = keys("levels", "targets").with(shape{"source": keys("info", "auth")})
	appShape         = keys("name", "aliases", "owners", "deployments", "repo", "path", "description", "not_applicable").with(shape{
		"placement": placementShape,
		"docs":      keys("title", "url", "path"), "links": linkShape, "connections": connectionShape,
		"facts": originShape.with(keys("fact")),
	})
	workspaceShape = keys("team", "parties").with(shape{
		"repos":    {"*": keys("path", "url")},
		"statuses": keys("name", "closed"),
		"roles":    keys("name", "description", "expected").with(attachmentShape),
		// A connector says whatever its users want to know about the tool.
		"connectors": {"*": attachmentShape.with(keys("*"))},
	})
)

type findings struct{ problems []model.Problem }

// add reports one field. What follows a secret-named field starts with a word such as "is" or "not",
// so that redacting the answer leaves the message whole.
func (f *findings) add(code, file, field, message string) {
	f.problems = append(f.problems, model.Problem{Code: code, File: file, Message: field + ": " + message})
}

func child(field, key string) string {
	if field == "" {
		return key
	}
	return field + "." + key
}

func (f *findings) unknownKeys(file, field string, value any, s shape) {
	if s == nil {
		return
	}
	switch v := value.(type) {
	case []any:
		for i, item := range v {
			f.unknownKeys(file, fmt.Sprintf("%s[%d]", field, i), item, s)
		}
	case map[string]any:
		for _, key := range slices.Sorted(maps.Keys(v)) {
			next, known := s[key]
			if !known {
				if next, known = s["*"]; !known {
					f.add(codeUnknownKey, file, child(field, key), "not a key that is read, so it is ignored")
					continue
				}
			}
			f.unknownKeys(file, child(field, key), v[key], next)
		}
	}
}

// secrets names each field holding what looks like a secret, never the value.
func (f *findings) secrets(file, field string, secret bool, value any) {
	switch v := value.(type) {
	case string:
		if shared.HoldsSecret(secret, v) || (strings.Contains(field, "read_only_commands[") && shared.CommandFlagsSecret(v)) {
			f.add(codePossibleSecret, file, field, "is what looks like a secret; name an environment variable instead")
		}
	case int, int64, uint64, float64:
		if secret {
			f.add(codePossibleSecret, file, field, "is what looks like a secret; name an environment variable instead")
		}
	case []any:
		for i, item := range v {
			f.secrets(file, fmt.Sprintf("%s[%d]", field, i), secret, item)
		}
	case map[string]any:
		for _, k := range slices.Sorted(maps.Keys(v)) {
			// In these the keys are names: a repo called `token-service` holds no secret by that.
			named := field == "repos" || field == "connectors" || field == "parties"
			f.secrets(file, child(field, k), !named && shared.SecretUnder(secret, k), v[k])
		}
	}
}

// file checks the text of one context file: its frontmatter and, for markdown, its body.
func (f *findings) file(contextDir, file string, s shape) {
	text, err := ReadStored(contextDir, file)
	if err != nil {
		return
	}
	var data any
	var body string
	if file == model.WorkspaceFile {
		data, err = ParseYAML(string(text), "workspace")
	} else {
		data, _, body, err = frontmatter(string(text))
	}
	// An unreadable file is already a problem.
	if err != nil {
		return
	}
	f.unknownKeys(file, "", data, s)
	f.secrets(file, "", false, data)
	f.secrets(file, "body", false, body)
}

// names is who answers to each lower-cased app name or alias.
func names(apps []model.LoadedApp) map[string][]string {
	owners := map[string][]string{}
	for _, app := range apps {
		owners[app.Name] = append(owners[app.Name], app.File)
	}
	for _, app := range apps {
		for _, alias := range app.Aliases {
			if key := strings.ToLower(alias); !slices.Contains(owners[key], app.File) {
				owners[key] = append(owners[key], app.File)
			}
		}
	}
	return owners
}

func (f *findings) apps(ctx model.Context) {
	owners := names(ctx.Apps)
	// An app file that could not be read is reported as that, not as a link to nothing.
	broken := map[string]bool{}
	for _, p := range ctx.Problems {
		broken[p.File] = true
	}
	places := map[[2]string]string{}
	for _, app := range ctx.Apps {
		for i, alias := range app.Aliases {
			others := slices.DeleteFunc(slices.Clone(owners[strings.ToLower(alias)]), func(file string) bool { return file == app.File })
			if len(others) > 0 {
				f.add(codeDuplicateAlias, app.File, fmt.Sprintf("aliases[%d]", i), "also the name or an alias of "+strings.Join(others, ", "))
			}
		}
		if app.Repo != "" {
			dir := ""
			if app.Path != nil {
				dir = strings.Trim(path.Clean("/"+*app.Path), "/")
			}
			if first, taken := places[[2]string{app.Repo, dir}]; taken {
				f.add(codeDuplicateRepoPath, app.File, "path", "same repo and path as "+first+", so `here` cannot name both; give each its own path")
			} else {
				places[[2]string{app.Repo, dir}] = app.File
			}
			if _, known := ctx.Workspace.Repos[app.Repo]; !known {
				f.add(codeUnknownRepo, app.File, "repo", "not a repo in "+model.WorkspaceFile)
			}
		}
		for i, link := range app.Links {
			to := strings.ToLower(strings.TrimSpace(link.To))
			if len(owners[to]) == 0 && !broken[model.AppsDir+"/"+to+model.MarkdownExt] && !broken[model.AppsDir] {
				f.add(codeDanglingLink, app.File, fmt.Sprintf("links[%d].to", i), "no app has this name or alias")
			}
		}
		for i, c := range app.Connections {
			// A workspace without connectors does not keep a list to check against.
			if _, known := ctx.Workspace.Connectors[c.Connector]; !known && len(ctx.Workspace.Connectors) > 0 {
				f.add(codeUnknownConnector, app.File, fmt.Sprintf("connections[%d].connector", i), "not a connector in "+model.WorkspaceFile)
			}
		}
		recorded := app.RecordedRoles()
		for _, role := range slices.Sorted(maps.Keys(app.NotApplicable)) {
			if slices.Contains(recorded, role) {
				f.add(codeRoleAlsoRecorded, app.File, "not_applicable."+role, "a connection, docs or deployments record this role; remove one of the two")
			}
		}
		for i, doc := range app.Docs {
			if doc.URL == "" && doc.Path == "" {
				f.add(codeDocWithoutTarget, app.File, fmt.Sprintf("docs[%d]", i), "needs a url or a path")
			}
		}
	}
}

// environment reports what in environment.md, or in a placement, selects nothing or not what was meant.
func (f *findings) environment(contextDir string, apps []model.LoadedApp) {
	env, err := ReadEnvironment(contextDir)
	// A broken file is already a problem.
	if err != nil {
		return
	}
	if env == nil {
		for _, app := range apps {
			if app.Placement != nil && len(app.Placement.Targets) > 0 {
				f.add(codeNoEnvironment, app.File, "placement.targets", "there is no "+model.EnvironmentFile+" to select from")
			}
			for i, c := range app.Connections {
				if c.Where != nil {
					f.add(codeNoEnvironment, app.File, fmt.Sprintf("connections[%d].where", i), "there is no "+model.EnvironmentFile+" to select from")
				}
			}
		}
		return
	}
	seen := map[string]bool{}
	for i, target := range env.Targets {
		field := fmt.Sprintf("targets[%d]", i)
		for _, level := range slices.Sorted(maps.Keys(target)) {
			if !slices.Contains(env.Levels, level) {
				f.add(codeUnknownLevel, model.EnvironmentFile, field+"."+level, "not one of levels")
			}
		}
		if key := fmt.Sprintf("%q", target); seen[key] {
			f.add(codeDuplicateTarget, model.EnvironmentFile, field, "repeats an earlier target")
		} else {
			seen[key] = true
		}
	}
	for _, app := range apps {
		listed := app.Placement != nil && len(app.Placement.Targets) > 0
		for i, c := range app.Connections {
			field := fmt.Sprintf("connections[%d].where", i)
			if c.Where != nil && !listed {
				f.add(codeUnmatchedTarget, app.File, field, "narrows nothing: the app lists no placement targets")
			}
			f.values(env, app.File, field, c.Where)
		}
		if !listed {
			continue
		}
		if len(env.Targets) == 0 {
			f.add(codeUnmatchedTarget, app.File, "placement.targets", model.EnvironmentFile+" lists no targets; list them or use lookup")
			continue
		}
		for i, entry := range app.Placement.Targets {
			field := fmt.Sprintf("placement.targets[%d]", i)
			before := len(f.problems)
			f.values(env, app.File, field+".where", entry.Where)
			f.values(env, app.File, field+".except", entry.Except)
			// Values that each exist need not exist together.
			if len(f.problems) == before && !slices.ContainsFunc(env.Targets, func(t map[string]string) bool { return env.Places(entry, t) }) {
				f.add(codeUnmatchedTarget, app.File, field+".where", "no target has all of these")
			}
		}
	}
}

// values reports the levels and values at field that no target has.
func (f *findings) values(env *model.Environment, file, field string, where map[string][]string) {
	for _, level := range slices.Sorted(maps.Keys(where)) {
		at := field + "." + level
		if !slices.Contains(env.Levels, level) {
			f.add(codeUnknownLevel, file, at, "not one of the levels, so nothing is selected")
			continue
		}
		for j, value := range where[level] {
			if len(env.Targets) > 0 && !slices.ContainsFunc(env.Targets, func(t map[string]string) bool { return t[level] == value }) {
				f.add(codeUnmatchedTarget, file, fmt.Sprintf("%s[%d]", at, j), "no target has this value")
			}
		}
	}
}

// connectorApps: the app a connector names counts as linked, so it has to exist.
func (f *findings) connectorApps(ctx model.Context) {
	owners := names(ctx.Apps)
	for _, key := range slices.Sorted(maps.Keys(ctx.Workspace.Connectors)) {
		if to, _ := ctx.Workspace.Connectors[key].Details["app"].(string); to != "" && len(owners[strings.ToLower(to)]) == 0 {
			f.add(codeDanglingLink, model.WorkspaceFile, "connectors."+key+".app", "no app has this name or alias")
		}
	}
}

// ContentProblems is what `check` reports about files that load.
func ContentProblems(contextDir string, ctx model.Context) ([]model.Problem, error) {
	f := &findings{}
	// Without workspace.yml, every repo and connector would look unknown.
	if !workspaceBroken(ctx) {
		f.apps(ctx)
		f.connectorApps(ctx)
		f.environment(contextDir, ctx.Apps)
		f.freshness(RepoDirs(contextDir), ctx.Apps)
	}
	f.file(contextDir, model.WorkspaceFile, workspaceShape)
	f.file(contextDir, model.EnvironmentFile, environmentShape)
	for _, subdir := range model.ContextSubdirs {
		// A linked directory is already a problem.
		files, err := ListContextMarkdown(contextDir, subdir)
		if err != nil {
			continue
		}
		s := shape(nil)
		if subdir == model.AppsDir {
			s = appShape
		}
		for _, file := range files {
			f.file(contextDir, file, s)
		}
	}
	// Skills, agents and plugins have no shape to check. Their text is read whole, so that a secret
	// counts also where the frontmatter does not parse.
	items, err := itemFiles(contextDir)
	for _, file := range items {
		// A linked directory is already a problem.
		if text, err := ReadStored(contextDir, file); err == nil {
			f.secrets(file, "text", false, string(text))
		}
	}
	return f.problems, err
}
