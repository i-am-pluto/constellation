// Package shared holds small helpers with no knowledge of the context repo.
package shared

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
)

const CLIName = "cstl"

func SHA256Hex(text string) string {
	sum := sha256.Sum256([]byte(text))
	return hex.EncodeToString(sum[:])
}

// RealPath is the absolute path with every symlink resolved.
func RealPath(path string) (string, error) {
	abs, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	return filepath.EvalSymlinks(abs)
}

// HomeDir is $HOME, or the user's home directory when unset.
func HomeDir() string {
	if home := os.Getenv("HOME"); home != "" {
		return home
	}
	home, _ := os.UserHomeDir()
	return home
}

// WriteFileAtomically replaces the file in one step, so a reader never sees half of it.
// The temporary file is hidden.
func WriteFileAtomically(file, content string) error {
	temporary := filepath.Join(filepath.Dir(file), "."+filepath.Base(file)+".tmp")
	if err := os.WriteFile(temporary, []byte(content), 0o666); err != nil {
		return err
	}
	return os.Rename(temporary, file)
}
