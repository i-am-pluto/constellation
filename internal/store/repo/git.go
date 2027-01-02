package repo

import (
	"os"
	"path/filepath"
	"strings"

	"constellation/internal/shared"
)

// What is read from the `.git` files of a code repo; no git process is run.

// checkout finds the git checkout holding dir: its root and its git directory.
func checkout(dir string) (root, gitDir string, ok bool) {
	for ; ; dir = filepath.Dir(dir) {
		dotGit := filepath.Join(dir, ".git")
		if stat, err := os.Stat(dotGit); err == nil {
			if stat.IsDir() {
				return dir, dotGit, true
			}
			// A linked worktree or a submodule has a file that says where its git directory is.
			target, found := strings.CutPrefix(readTrimmed(dotGit), "gitdir: ")
			if !found {
				return "", "", false
			}
			return dir, resolveFrom(dir, target), true
		}
		if dir == filepath.Dir(dir) {
			return "", "", false
		}
	}
}

// Root is the main checkout of the repo holding dir; false when dir is gone or in no repo.
func Root(dir string) (string, bool) {
	if _, err := os.Stat(dir); err != nil {
		return "", false
	}
	root, gitDir, ok := checkout(dir)
	if !ok {
		return "", false
	}
	if common, linked := commonDir(gitDir); linked && filepath.Base(common) == ".git" {
		return filepath.Dir(common), true
	}
	return root, true
}

// readTrimmed is "" when the file cannot be read.
func readTrimmed(file string) string {
	text, _ := os.ReadFile(file)
	return strings.TrimSpace(string(text))
}

// commonDir is where a linked worktree's git directory keeps what it shares with the main checkout.
func commonDir(gitDir string) (dir string, linked bool) {
	if target := readTrimmed(filepath.Join(gitDir, "commondir")); target != "" {
		return resolveFrom(gitDir, target), true
	}
	return gitDir, false
}

// Head is the commit checked out in the repo holding dir, "" when that cannot be told.
func Head(dir string) string {
	_, gitDir, ok := checkout(dir)
	if !ok {
		return ""
	}
	head := readTrimmed(filepath.Join(gitDir, "HEAD"))
	ref, symbolic := strings.CutPrefix(head, "ref: ")
	if !symbolic {
		return head
	}
	common, _ := commonDir(gitDir)
	if sha := readTrimmed(filepath.Join(common, filepath.FromSlash(ref))); sha != "" {
		return sha
	}
	for line := range strings.Lines(readTrimmed(filepath.Join(common, "packed-refs"))) {
		if sha, name, found := strings.Cut(strings.TrimSpace(line), " "); found && name == ref {
			return sha
		}
	}
	return ""
}

// MainCheckout is where a directory of a linked worktree is in the main checkout; directories that
// only the worktree has are left off.
func MainCheckout(dir string) (string, bool) {
	here, err := shared.RealPath(dir)
	if err != nil {
		return "", false
	}
	root, gitDir, ok := checkout(here)
	if !ok {
		return "", false
	}
	common, linked := commonDir(gitDir)
	rel, err := filepath.Rel(root, here)
	if !linked || err != nil || filepath.Base(common) != ".git" {
		return "", false
	}
	main := filepath.Dir(common)
	for at := filepath.Join(main, rel); at != main; at = filepath.Dir(at) {
		if _, err := os.Stat(at); err == nil {
			return at, true
		}
	}
	return main, true
}
