package repo

import (
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"constellation/internal/model"
	"constellation/internal/shared"
)

// Where the user config, the context repo, its code repos and its index live on disk.

const dbHashLength = 12

func HasWorkspaceFile(dir string) bool {
	_, err := os.Stat(filepath.Join(dir, model.WorkspaceFile))
	return err == nil
}

// RequireWorkspaceFile fails when dir is no context repo, so a moved one does not read as an empty one.
func RequireWorkspaceFile(dir string) error {
	if !HasWorkspaceFile(dir) {
		return model.Errorf(model.CodeUnavailable, "no %s in %s", model.WorkspaceFile, dir)
	}
	return nil
}

func userDir(env string, fallback ...string) string {
	if dir := os.Getenv(env); dir != "" {
		return dir
	}
	return filepath.Join(append([]string{shared.HomeDir()}, fallback...)...)
}

func UserConfigPath() string {
	return filepath.Join(userDir("XDG_CONFIG_HOME", ".config"), shared.CLIName, "config.json")
}

func resolveFrom(base, path string) string {
	if !filepath.IsAbs(path) {
		path = filepath.Join(base, path)
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return filepath.Clean(path)
	}
	return abs
}

// configuredContext is the context pointer in the user config, "" when there is none or it is unreadable.
func configuredContext() string {
	file := UserConfigPath()
	text, err := os.ReadFile(file)
	if err != nil {
		return ""
	}
	var config struct{ Context string }
	if json.Unmarshal(text, &config) != nil || config.Context == "" {
		return ""
	}
	return resolveFrom(filepath.Dir(file), config.Context)
}

// ResolveContextDir takes, in order: `--context`, `CSTL_CONTEXT`, the user config, a `workspace.yml` at or above cwd.
// The config comes first so that a directory cannot take over the context. "" when there is none.
func ResolveContextDir(flag, cwd string) string {
	explicit := flag
	if explicit == "" {
		explicit = os.Getenv(model.EnvContext)
	}
	if explicit != "" {
		return resolveFrom(cwd, explicit)
	}
	if configured := configuredContext(); configured != "" {
		return configured
	}
	for dir := filepath.Clean(cwd); ; dir = filepath.Dir(dir) {
		if HasWorkspaceFile(dir) {
			return dir
		}
		if dir == filepath.Dir(dir) {
			return ""
		}
	}
}

// ResolveRepoPath reads a repo path from workspace.yml: `~` is the home directory,
// anything relative is under the context repo.
func ResolveRepoPath(contextDir, path string) string {
	if path == "~" || strings.HasPrefix(path, "~/") {
		path = shared.HomeDir() + path[1:]
	}
	return resolveFrom(contextDir, path)
}

func DatabasePath(contextDir string) (string, error) {
	if override := os.Getenv(model.EnvDatabase); override != "" {
		return override, nil
	}
	real, err := shared.RealPath(contextDir)
	if err != nil {
		return "", err
	}
	hash := shared.SHA256Hex(real)[:dbHashLength]
	return filepath.Join(userDir("XDG_DATA_HOME", ".local", "share"), shared.CLIName, hash+".db"), nil
}

// Init creates a context repo, points the user config at it and returns its absolute path.
func Init(target string, force bool) (string, error) {
	dir, err := filepath.Abs(target)
	if err != nil {
		return "", err
	}
	file := UserConfigPath()
	// Read first, so nothing is created when the config would be refused.
	config, err := readUserConfig(file, force)
	if err != nil {
		return "", err
	}
	if current, ok := config["context"].(string); ok && current != "" && !force && resolveFrom(filepath.Dir(file), current) != dir {
		return "", model.Errorf(model.CodeConflict, "%s already points at %s; pass --force to replace it", file, current)
	}
	if err := createContext(dir); err != nil {
		return "", err
	}
	config["context"] = dir
	return dir, writeUserConfig(file, config)
}

// readUserConfig is empty when there is no config, or when force replaces an unreadable one.
func readUserConfig(file string, force bool) (map[string]any, error) {
	text, err := os.ReadFile(file)
	if errors.Is(err, fs.ErrNotExist) {
		return map[string]any{}, nil
	}
	var config map[string]any
	if err == nil && json.Unmarshal(text, &config) == nil && config != nil {
		return config, nil
	}
	if !force {
		return nil, model.Errorf(model.CodeInvalidFile, "cannot read %s; fix it or pass --force", file)
	}
	return map[string]any{}, nil
}

func writeUserConfig(file string, config map[string]any) error {
	out, err := json.MarshalIndent(config, "", "  ")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(file), 0o777); err != nil {
		return err
	}
	return os.WriteFile(file, append(out, '\n'), 0o666)
}

// createContext adds what is missing and never overwrites workspace.yml.
func createContext(dir string) error {
	for _, subdir := range append([]string{model.SkillsDir, model.AgentsDir, model.PluginsDir}, model.ContextSubdirs...) {
		if err := os.MkdirAll(filepath.Join(dir, subdir), 0o777); err != nil {
			return err
		}
	}
	if err := ignoreLockFile(dir); err != nil {
		return err
	}
	workspace, err := os.OpenFile(filepath.Join(dir, model.WorkspaceFile), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o666)
	if errors.Is(err, fs.ErrExist) {
		return nil
	}
	if err != nil {
		return err
	}
	_, err = workspace.WriteString(model.EmptyWorkspace)
	return errors.Join(err, workspace.Close())
}

const gitIgnore = ".gitignore"

// ignoreLockFile adds the lock file to .gitignore. A linked one is left alone.
func ignoreLockFile(dir string) error {
	text, err := ReadStored(dir, gitIgnore)
	if errors.Is(err, ErrLink) || slices.Contains(strings.Split(string(text), "\n"), model.LockFile) {
		return nil
	}
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	if len(text) > 0 && text[len(text)-1] != '\n' {
		text = append(text, '\n')
	}
	return shared.WriteFileAtomically(filepath.Join(dir, gitIgnore), string(text)+model.LockFile+"\n")
}
