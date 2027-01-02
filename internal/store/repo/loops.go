package repo

import (
	"errors"
	"io/fs"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
)

func parseLoop(name, text string) (loop model.Loop, err error) {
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
		fail("name", "must equal the file name "+name)
	}
	return model.Loop{Name: name, Description: readString(raw["description"], "description"),
		Every: readString(raw["every"], "every"), Body: body}, nil
}

// FindLoop is the context repo's loop of that name, else the bundled one.
func FindLoop(contextDir, name string) (model.Loop, error) {
	missing := model.Errorf(model.CodeNotFound, "no loop %q. Run: cstl loops", name)
	if !model.NamePattern.MatchString(name) {
		return model.Loop{}, missing
	}
	file := model.LoopsDir + "/" + name + model.MarkdownExt
	text, err := ReadStored(contextDir, file)
	source := filepath.Join(contextDir, filepath.FromSlash(file))
	if errors.Is(err, fs.ErrNotExist) {
		var ok bool
		if text, ok = bundledText(model.LoopsDir, name); !ok {
			return model.Loop{}, missing
		}
		source, err = bundledSource, nil
	}
	if err != nil {
		return model.Loop{}, model.Errorf(model.CodeInvalidFile, "%s: %v", file, err)
	}
	loop, err := parseLoop(name, string(text))
	if err != nil {
		return model.Loop{}, model.Errorf(model.CodeInvalidFile, "%s: %v", file, err)
	}
	loop.Source = source
	return loop, nil
}

// ListLoops is every loop, bundled or stored; one that cannot be used carries why.
func ListLoops(contextDir string) ([]model.Loop, error) {
	names := bundledNames(model.LoopsDir)
	// Nothing is read through a linked directory.
	if _, err := storedPath(contextDir, model.LoopsDir); !errors.Is(err, ErrLink) {
		files, err := ListMarkdownFiles(filepath.Join(contextDir, model.LoopsDir))
		if err != nil {
			return nil, err
		}
		for _, file := range files {
			if !strings.HasPrefix(file, ".") {
				names = append(names, strings.TrimSuffix(file, model.MarkdownExt))
			}
		}
	}
	slices.Sort(names)
	loops := []model.Loop{}
	for _, name := range slices.Compact(names) {
		loop, err := FindLoop(contextDir, name)
		if err != nil {
			loop = model.Loop{Name: name, Error: err.Error()}
		}
		loops = append(loops, loop)
	}
	return loops, nil
}
