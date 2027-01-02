package repo

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"

	"constellation/internal/model"
)

var (
	// `plugin@marketplace`; neither half can be read as a flag.
	pluginSource = regexp.MustCompile(`^[A-Za-z0-9][\w.-]*@[A-Za-z0-9][\w.-]*$`)
	// `name@latest` or `name@1.2.0` is an npm package to a harness, not a marketplace plugin.
	npmVersion = regexp.MustCompile(`(?i)@(?:latest|next|beta|alpha|canary|rc|dev|nightly|stable|v?\d[\w.-]*)$`)
	// owner/repo, a URL, git SSH or a path. Nothing a shell reads specially: it is shown in a command to run.
	marketplaceSource = regexp.MustCompile(`^[\w.~/][\w.~/:@%+=#-]*$`)
	urlCredentials    = regexp.MustCompile(`://[^/]*@`)
)

// ErrLink refuses to read through a symlink, which could point outside the repo.
var ErrLink error = model.Errorf(model.CodeInvalidFile, "is a link; links are not followed")

// storedPath is where parts lead below root, the context repo or a code repo, failing when the way there
// crosses a link.
func storedPath(root string, parts ...string) (string, error) {
	at := root
	for _, part := range parts {
		at = filepath.Join(at, part)
		stat, err := os.Lstat(at)
		if err != nil {
			return "", err
		}
		if stat.Mode()&fs.ModeSymlink != 0 {
			return "", ErrLink
		}
	}
	return at, nil
}

// ReadStored reads a file of the context repo, named by its slash-separated path in it.
func ReadStored(contextDir, file string) ([]byte, error) {
	path, err := storedPath(contextDir, strings.Split(file, "/")...)
	if err != nil {
		return nil, err
	}
	return os.ReadFile(path)
}

// FindItem is the stored item, or the bundled agent of that name. It is nil when there is none, it is reached through a link, or the name could leave its directory.
func FindItem(contextDir, kind, name string) *model.Item {
	if !model.NamePattern.MatchString(name) {
		return nil
	}
	if kind != "plugin" {
		parts := []string{model.AgentsDir, name + model.MarkdownExt}
		if kind == "skill" {
			parts = []string{model.SkillsDir, name, model.SkillFile}
		}
		if path, err := storedPath(contextDir, parts...); err == nil {
			return &model.Item{Kind: kind, Path: path}
		}
		if kind == "agent" {
			return bundledAgent(contextDir, name)
		}
		return nil
	}
	manifest, noManifest := storedPath(contextDir, append([]string{model.PluginsDir, name}, strings.Split(model.PluginManifest, "/")...)...)
	published, noPublished := storedPath(contextDir, model.PluginsDir, name, model.PublishedPluginFile)
	// Exactly one form: with both, which one to install would be a guess.
	switch {
	case noManifest == nil && noPublished != nil:
		return &model.Item{Kind: kind, Path: manifest}
	case noPublished == nil && noManifest != nil:
		return &model.Item{Kind: kind, Path: published, Published: true}
	}
	return nil
}

func ParseAgent(name, text string) (agent model.Agent, err error) {
	defer catch(&err)
	node, present, body, err := splitFrontmatter(text)
	check(err)
	if !present {
		fail("frontmatter", "is required, between two --- lines")
	}
	data, err := (&converter{}).value(node)
	check(err)
	raw := readMap(data, "frontmatter")
	if raw["name"] != name {
		fail("name", fmt.Sprintf("must equal the file name %q", name))
	}
	agent = model.Agent{Description: readString(raw["description"], "description"), Body: body, Settings: map[string][]model.Field{}}
	for _, harness := range model.Harnesses {
		if raw[harness] == nil {
			continue
		}
		readMap(raw[harness], harness)
		for i := 0; i+1 < len(node.Content); i += 2 {
			if node.Content[i].Value == harness {
				agent.Settings[harness], err = orderedFields(node.Content[i+1])
				check(err)
			}
		}
	}
	return agent, nil
}

func ParsePublishedPlugin(text string) (plugin model.PublishedPlugin, err error) {
	defer catch(&err)
	data, err := ParseYAML(text, "plugin")
	check(err)
	raw := readMap(data, "plugin")
	plugin.Source = readString(raw["source"], "source")
	if !pluginSource.MatchString(plugin.Source) || npmVersion.MatchString(plugin.Source) {
		fail("source", "must be <plugin>@<marketplace>, not a package version")
	}
	if raw["marketplace"] == nil {
		return plugin, nil
	}
	plugin.Marketplace = readString(raw["marketplace"], "marketplace")
	if !marketplaceSource.MatchString(plugin.Marketplace) || urlCredentials.MatchString(plugin.Marketplace) {
		fail("marketplace", "must be owner/repo, a URL without credentials, or a path")
	}
	return plugin, nil
}

// ParseManifest returns the description of a stored plugin's plugin.json.
func ParseManifest(name, text string) (description string, err error) {
	defer catch(&err)
	var data any
	if json.Unmarshal([]byte(text), &data) != nil {
		fail("plugin.json", "invalid JSON")
	}
	raw := readMap(data, "plugin.json")
	// The harness loads it under the manifest's name.
	if raw["name"] != name {
		fail("plugin.json name", fmt.Sprintf("must equal the folder name %q", name))
	}
	description, _ = raw["description"].(string)
	return description, nil
}

// describe fills in what the file says about the item. It fails when an agent or plugin file is unusable.
func describe(listed *model.ListedItem, item model.Item) error {
	text, err := ItemText(item)
	if err != nil {
		return err
	}
	switch {
	case item.Kind == "skill":
		// A skill needs no frontmatter, so one that cannot be read just has no description.
		if data, _, _, err := frontmatter(string(text)); err == nil {
			if m, ok := data.(map[string]any); ok {
				listed.Description, _ = m["description"].(string)
			}
		}
	case item.Kind == "agent":
		agent, err := ParseAgent(listed.Name, string(text))
		listed.Description = agent.Description
		return err
	case item.Published:
		plugin, err := ParsePublishedPlugin(string(text))
		listed.Source, listed.Marketplace = plugin.Source, plugin.Marketplace
		return err
	default:
		listed.Description, err = ParseManifest(listed.Name, string(text))
		return err
	}
	return nil
}

// linkedKindDir says whether the directory holding a kind is a link, so nothing in it is read.
func linkedKindDir(contextDir, kind string) bool {
	_, err := storedPath(contextDir, kindDir(kind))
	return errors.Is(err, ErrLink)
}

func kindDir(kind string) string {
	switch kind {
	case "skill":
		return model.SkillsDir
	case "agent":
		return model.AgentsDir
	}
	return model.PluginsDir
}

// storedNames is every visible name in a kind's directory, whether or not it is usable.
func storedNames(contextDir, kind string) ([]string, error) {
	if linkedKindDir(contextDir, kind) {
		return nil, fmt.Errorf("%s: %w", kindDir(kind), ErrLink)
	}
	var names []string
	if kind == "agent" {
		files, err := ListMarkdownFiles(filepath.Join(contextDir, model.AgentsDir))
		for _, file := range files {
			if !strings.HasPrefix(file, ".") {
				names = append(names, strings.TrimSuffix(file, model.MarkdownExt))
			}
		}
		return names, err
	}
	entries, err := os.ReadDir(filepath.Join(contextDir, kindDir(kind)))
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	for _, e := range entries {
		if !strings.HasPrefix(e.Name(), ".") && !e.Type().IsRegular() {
			names = append(names, e.Name())
		}
	}
	return names, err
}

// ItemNotes is what search looks at in each usable skill, agent and plugin.
func ItemNotes(contextDir string) ([]model.Note, error) {
	var notes []model.Note
	for _, kind := range model.Kinds {
		items, err := ListItems(contextDir, kind)
		// Nothing is read through a linked directory; `check` says so.
		if errors.Is(err, ErrLink) {
			continue
		}
		if err != nil {
			return nil, err
		}
		for _, item := range items {
			// Search is over what the team wrote, not what cstl ships.
			if item.Error != "" || item.Source == bundledSource && item.Path == "" {
				continue
			}
			text, err := os.ReadFile(item.Path)
			if err != nil {
				return nil, err
			}
			notes = append(notes, model.Note{Kind: kind, File: item.Name, Title: item.Name, Body: item.Description + "\n" + string(text)})
		}
	}
	return notes, nil
}

// itemFiles is the file behind each skill, agent and plugin, relative to the context repo.
func itemFiles(contextDir string) ([]string, error) {
	var files []string
	for _, kind := range model.Kinds {
		names, err := storedNames(contextDir, kind)
		if errors.Is(err, ErrLink) {
			files = append(files, kindDir(kind))
			continue
		}
		if err != nil {
			return nil, err
		}
		for _, name := range names {
			if item := FindItem(contextDir, kind, name); item != nil && item.Text == nil {
				file, err := filepath.Rel(contextDir, item.Path)
				if err != nil {
					return nil, err
				}
				files = append(files, file)
			}
		}
	}
	return files, nil
}

func itemFile(kind, name string) string {
	switch kind {
	case "skill":
		return filepath.Join(model.SkillsDir, name, model.SkillFile)
	case "agent":
		return filepath.Join(model.AgentsDir, name+model.MarkdownExt)
	}
	return fmt.Sprintf("one of %s or %s", filepath.Join(model.PluginsDir, name, model.PluginManifest), filepath.Join(model.PluginsDir, name, model.PublishedPluginFile))
}

func ListItems(contextDir, kind string) ([]model.ListedItem, error) {
	names, err := storedNames(contextDir, kind)
	if err != nil {
		return nil, err
	}
	items := []model.ListedItem{}
	for _, name := range withBundled(kind, names) {
		item := FindItem(contextDir, kind, name)
		if item == nil {
			reason := "name must match " + model.NamePattern.String()
			if model.NamePattern.MatchString(name) {
				reason = "needs " + itemFile(kind, name)
			}
			items = append(items, model.ListedItem{Name: name, Error: reason})
			continue
		}
		listed := model.ListedItem{Name: name, Path: item.Path}
		if item.Text != nil {
			listed.Source = bundledSource
		}
		if err := describe(&listed, *item); err != nil {
			listed = model.ListedItem{Name: name, Path: item.Path, Error: err.Error()}
		}
		items = append(items, listed)
	}
	return items, nil
}

// ItemProblems is listed items that have no file, once for each file that lists them,
// and stored items that are unusable.
func ItemProblems(contextDir string, ctx model.Context) ([]model.Problem, error) {
	problems := []model.Problem{}
	listed := listings(ctx)
	repos := repoSet{known: ctx.Workspace.Repos, dirs: RepoDirs(contextDir)}
	if workspaceBroken(ctx) {
		repos.known = nil
	}
	for _, kind := range model.Kinds {
		problems = append(problems, missingItems(contextDir, repos, kind, listed)...)
		if linkedKindDir(contextDir, kind) {
			problems = append(problems, model.Problem{File: kindDir(kind), Message: ErrLink.Error()})
			continue
		}
		check := unusableItems
		// A folder under `skills/` without a SKILL.md is only a problem when something lists it.
		if kind == "skill" {
			check = linkedSkills
		}
		unusable, err := check(contextDir, kind)
		if err != nil {
			return nil, err
		}
		problems = append(problems, unusable...)
	}
	return problems, nil
}

func listings(ctx model.Context) []listing {
	workspace := listing{file: model.WorkspaceFile}
	for _, key := range slices.Sorted(maps.Keys(ctx.Workspace.Connectors)) {
		workspace.lists = append(workspace.lists, ctx.Workspace.Connectors[key].Attachments)
	}
	for _, r := range ctx.Workspace.Roles {
		workspace.lists = append(workspace.lists, r.Attachments)
	}
	out := []listing{workspace}
	for _, app := range ctx.Apps {
		l := listing{file: app.File}
		for _, link := range app.Links {
			l.lists = append(l.lists, link.Attachments)
		}
		for _, c := range app.Connections {
			l.lists = append(l.lists, c.Attachments)
		}
		out = append(out, l)
	}
	return out
}

func missingItems(contextDir string, repos repoSet, kind string, listed []listing) []model.Problem {
	var problems []model.Problem
	for _, l := range listed {
		seen := map[[2]string]bool{}
		for _, lists := range l.lists {
			for _, entry := range *lists.List(kind) {
				key := [2]string{entry.Repo, entry.Name(kind)}
				if !seen[key] {
					if code, message := repos.entryProblem(contextDir, kind, entry); message != "" {
						problems = append(problems, model.Problem{Code: code, File: l.file, Message: message})
					}
				}
				seen[key] = true
			}
		}
	}
	return problems
}

func linkedSkills(contextDir, kind string) ([]model.Problem, error) {
	names, err := storedNames(contextDir, kind)
	var problems []model.Problem
	for _, name := range names {
		if _, err := storedPath(contextDir, model.SkillsDir, name, model.SkillFile); errors.Is(err, ErrLink) {
			problems = append(problems, model.Problem{File: filepath.Join(model.SkillsDir, name), Message: ErrLink.Error()})
		}
	}
	return problems, err
}

func unusableItems(contextDir, kind string) ([]model.Problem, error) {
	items, err := ListItems(contextDir, kind)
	var problems []model.Problem
	for _, item := range items {
		if item.Error == "" {
			continue
		}
		file := filepath.Join(model.PluginsDir, item.Name)
		if kind == "agent" {
			file = itemFile(kind, item.Name)
		}
		problems = append(problems, model.Problem{File: file, Message: item.Error})
	}
	return problems, err
}
