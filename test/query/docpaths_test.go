package query_test

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"constellation/internal/model"
)

func TestDocPathsThatLeaveTheRepoAreNotOpenable(t *testing.T) {
	x := setup(t, files{
		"apps/shop.md": "---\nname: shop\nrepo: orders\ndocs:\n" +
			"  - { title: ok, path: docs/ok.md }\n  - { title: gone, path: gone.md }\n" +
			"  - { title: up, path: ../secret }\n  - { title: absolute, path: /etc/hosts }\n" +
			"  - { title: linked, path: out/secret }\n  - { title: dotted, path: gone/../out/secret }\n---\n",
	})
	dir := filepath.Join(x.ContextDir, "../orders")
	if err := os.Mkdir(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(t.TempDir(), filepath.Join(dir, "out")); err != nil {
		t.Fatal(err)
	}
	expected := []model.Doc{
		{Title: "ok", Path: filepath.Join(dir, "docs/ok.md")}, {Title: "gone", Path: filepath.Join(dir, "gone.md")},
		{Title: "up"}, {Title: "absolute"}, {Title: "linked"}, {Title: "dotted"},
	}
	whole, asked := view(t, x, "shop"), how(t, x, "shop", "docs")
	want(t, whole.App.Docs, expected)
	want(t, asked.Docs, expected)
	for _, warnings := range [][]string{whole.Warnings, asked.Warnings} {
		text := strings.Join(warnings, ";")
		for _, field := range []string{"docs[2]", "docs[3]", "docs[4]", "docs[5]"} {
			if !strings.Contains(text, field) {
				t.Errorf("no warning for %s: %v", field, warnings)
			}
		}
	}
}
