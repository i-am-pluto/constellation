package repo

import (
	"errors"
	"io/fs"
	"os"
	"path"
	"slices"
	"strings"

	"constellation/internal/model"
	assets "constellation/plugin/cstl"
)

// bundledSource marks a listed item or loop that ships with cstl.
const bundledSource = "cstl"

// bundledNames is what cstl ships in a directory of assets.
func bundledNames(dir string) []string {
	entries, _ := fs.ReadDir(assets.Files, dir)
	names := make([]string, len(entries))
	for i, e := range entries {
		names[i] = strings.TrimSuffix(e.Name(), model.MarkdownExt)
	}
	return names
}

func bundledText(dir, name string) ([]byte, bool) {
	text, err := assets.Files.ReadFile(path.Join(dir, name+model.MarkdownExt))
	return text, err == nil
}

// bundledAgent answers only when the context repo has nothing under that name: a file there that
// cannot be used, such as a link, must not silently give way to another agent.
func bundledAgent(contextDir, name string) *model.Item {
	if _, err := storedPath(contextDir, model.AgentsDir, name+model.MarkdownExt); !errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if text, ok := bundledText(model.AgentsDir, name); ok {
		return &model.Item{Kind: "agent", Text: text}
	}
	return nil
}

// ItemText is what an item's file says, wherever it is kept.
func ItemText(item model.Item) ([]byte, error) {
	if item.Text != nil {
		return item.Text, nil
	}
	return os.ReadFile(item.Path)
}

// withBundled adds the names cstl ships to the stored ones, in order.
func withBundled(kind string, names []string) []string {
	if kind != "agent" {
		return names
	}
	names = append(names, bundledNames(model.AgentsDir)...)
	slices.Sort(names)
	return slices.Compact(names)
}
