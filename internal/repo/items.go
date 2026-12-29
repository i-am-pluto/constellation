package repo

// The skills, agents and plugins a context repo stores.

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
}

// isStored says whether parts lead to something without crossing a link, which could point outside the repo.
func isStored(contextDir string, parts ...string) (string, bool) {
	at := contextDir
	for _, part := range parts {
		at = filepath.Join(at, part)
		stat, err := os.Lstat(at)
		if err != nil || stat.Mode()&fs.ModeSymlink != 0 {
			return "", false
		}
	}
	return at, true
}

// FindItem is nil when there is none, it is reached through a link, or the name could leave its directory.
func FindItem(contextDir, kind, name string) *Item {
	if !NamePattern.MatchString(name) {
		return nil
	}
	if kind != "plugin" {
		parts := []string{AgentsDir, name + MarkdownExt}
		if kind == "skill" {
			parts = []string{SkillsDir, name, SkillFile}
		}
		if path, ok := isStored(contextDir, parts...); ok {
			return &Item{Kind: kind, Path: path}
		}
		return nil
	}
	manifest, hasManifest := isStored(contextDir, append([]string{PluginsDir, name}, strings.Split(PluginManifest, "/")...)...)
	published, hasPublished := isStored(contextDir, PluginsDir, name, PublishedPluginFile)
	// Exactly one form: with both, which one to install would be a guess.
	switch {
	case hasManifest && !hasPublished:
		return &Item{Kind: kind, Path: manifest}
	case hasPublished && !hasManifest:
		return &Item{Kind: kind, Path: published, Published: true}
	}
	return nil
}

func ParseAgent(name, text string) (agent Agent, err error) {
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
	agent = Agent{Description: readString(raw["description"], "description"), Body: body, Settings: map[string][]Field{}}
	for _, harness := range Harnesses {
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

func ParsePublishedPlugin(text string) (plugin PublishedPlugin, err error) {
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

type ListedItem struct {
	Name        string `json:"name"`
	Path        string `json:"path,omitempty"`
	Description string `json:"description,omitempty"`
	Source      string `json:"source,omitempty"`
	Marketplace string `json:"marketplace,omitempty"`
	Error       string `json:"error,omitempty"`
}

// describe fills in what the file says about the item. It fails when an agent or plugin file is unusable.
func describe(listed *ListedItem, item Item) error {
	text, err := os.ReadFile(item.Path)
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

// storedNames is every visible name in a kind's directory, whether or not it is usable.
func storedNames(contextDir, kind string) ([]string, error) {
	var names []string
	if kind == "agent" {
		files, err := ListMarkdownFiles(filepath.Join(contextDir, AgentsDir))
		for _, file := range files {
			if !strings.HasPrefix(file, ".") {
				names = append(names, strings.TrimSuffix(file, MarkdownExt))
			}
		}
		return names, err
	}
	dir := PluginsDir
	if kind == "skill" {
		dir = SkillsDir
	}
	entries, err := os.ReadDir(filepath.Join(contextDir, dir))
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

func itemFile(kind, name string) string {
	switch kind {
	case "skill":
		return filepath.Join(SkillsDir, name, SkillFile)
	case "agent":
		return filepath.Join(AgentsDir, name+MarkdownExt)
	}
	return fmt.Sprintf("one of %s or %s", filepath.Join(PluginsDir, name, PluginManifest), filepath.Join(PluginsDir, name, PublishedPluginFile))
}

func ListItems(contextDir, kind string) ([]ListedItem, error) {
	names, err := storedNames(contextDir, kind)
	if err != nil {
		return nil, err
	}
	items := []ListedItem{}
	for _, name := range names {
		item := FindItem(contextDir, kind, name)
		if item == nil {
			reason := "name must match " + NamePattern.String()
			if NamePattern.MatchString(name) {
				reason = "needs " + itemFile(kind, name)
			}
			items = append(items, ListedItem{Name: name, Error: reason})
			continue
		}
		listed := ListedItem{Name: name, Path: item.Path}
		if err := describe(&listed, *item); err != nil {
			listed = ListedItem{Name: name, Path: item.Path, Error: err.Error()}
		}
		items = append(items, listed)
	}
	return items, nil
}

// LocatedEntry is an entry with where its file is, or that there is none.
type LocatedEntry struct {
	Entry
	Path    string `json:"path,omitempty"`
	Missing bool   `json:"missing,omitempty"`
}

func LocateEntry(contextDir, kind string, entry Entry) LocatedEntry {
	if item := FindItem(contextDir, kind, entry.Name(kind)); item != nil {
		return LocatedEntry{Entry: entry, Path: item.Path}
	}
	return LocatedEntry{Entry: entry, Missing: true}
}

// ItemProblems is listed items that have no file, once for each file that lists them,
// and stored items that are unusable.
func ItemProblems(contextDir string, ctx Context) ([]Problem, error) {
	problems := []Problem{}
	listed := listings(ctx)
	for _, kind := range Kinds {
		problems = append(problems, missingItems(contextDir, kind, listed)...)
		// A folder under `skills/` without a SKILL.md is only a problem when something lists it.
		if kind == "skill" {
			continue
		}
		unusable, err := unusableItems(contextDir, kind)
		if err != nil {
			return nil, err
		}
		problems = append(problems, unusable...)
	}
	return problems, nil
}

// listing is what one file lists.
type listing struct {
	file  string
	lists []Attachments
}

func listings(ctx Context) []listing {
	workspace := listing{file: WorkspaceFile}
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

func missingItems(contextDir, kind string, listed []listing) []Problem {
	var problems []Problem
	for _, l := range listed {
		seen := map[string]bool{}
		for _, lists := range l.lists {
			for _, entry := range *lists.List(kind) {
				name := entry.Name(kind)
				if !seen[name] && FindItem(contextDir, kind, name) == nil {
					problems = append(problems, Problem{l.file, fmt.Sprintf("%s %q has no %s", kind, name, itemFile(kind, name))})
				}
				seen[name] = true
			}
		}
	}
	return problems
}

func unusableItems(contextDir, kind string) ([]Problem, error) {
	items, err := ListItems(contextDir, kind)
	var problems []Problem
	for _, item := range items {
		if item.Error == "" {
			continue
		}
		file := filepath.Join(PluginsDir, item.Name)
		if kind == "agent" {
			file = itemFile(kind, item.Name)
		}
		problems = append(problems, Problem{file, item.Error})
	}
	return problems, err
}
