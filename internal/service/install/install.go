// Package install puts a context repo's skills, agents and plugins into a harness.
package install

import (
	"bytes"
	"cmp"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"constellation/internal/model"
	"constellation/internal/shared"
	"constellation/internal/store/repo"
)

const (
	// A marketplace may have to be cloned first.
	installTimeout = 300 * time.Second
	outputTail     = 2000
)

const (
	absent    = "absent"
	same      = "same"
	different = "different"
	newNote   = "a new session may be needed to see it"
)

func harnessDir(harness string) string {
	if harness == "omp" {
		if dir := os.Getenv("PI_CODING_AGENT_DIR"); dir != "" {
			return dir
		}
		return filepath.Join(shared.HomeDir(), ".omp", "agent")
	}
	if dir := os.Getenv("CLAUDE_CONFIG_DIR"); dir != "" {
		return dir
	}
	return filepath.Join(shared.HomeDir(), ".claude")
}

// snapshot is every file and folder below root, with what makes two copies equal. It fails on anything else, links included.
func snapshot(root, below string) ([]entry, error) {
	names, err := os.ReadDir(filepath.Join(root, below))
	if err != nil {
		return nil, err
	}
	var out []entry
	for _, n := range names {
		path := filepath.Join(below, n.Name())
		full := filepath.Join(root, path)
		stat, err := os.Lstat(full)
		if err != nil {
			return nil, err
		}
		switch {
		case stat.IsDir():
			inner, err := snapshot(root, path)
			if err != nil {
				return nil, err
			}
			out = append(append(out, entry{path: path, dir: true}), inner...)
		case stat.Mode().IsRegular():
			content, err := os.ReadFile(full)
			if err != nil {
				return nil, err
			}
			out = append(out, entry{path: path, content: content, executable: stat.Mode()&0o111 != 0})
		default:
			return nil, model.Errorf(model.CodeInvalidFile, "%s is not a regular file", full)
		}
	}
	return out, nil
}

func exists(path string) bool {
	_, err := os.Lstat(path)
	return err == nil
}

// readTarget is nil, false when the target cannot be read as a plain folder.
func readTarget(target string) ([]entry, bool) {
	if stat, err := os.Lstat(target); err != nil || !stat.IsDir() {
		return nil, false
	}
	found, err := snapshot(target, "")
	return found, err == nil
}

func compareFolders(source []entry, target string, found []entry, readable bool) string {
	if !exists(target) {
		return absent
	}
	if readable && slices.EqualFunc(source, found, func(a, b entry) bool {
		return a.path == b.path && a.dir == b.dir && a.executable == b.executable && bytes.Equal(a.content, b.content)
	}) {
		return same
	}
	return different
}

// writeFolder writes exactly what was read and checked. The old folder is moved aside, not deleted,
// until the new one is in place, so a failure leaves it as it was.
func writeFolder(entries []entry, target string) (err error) {
	if err := os.MkdirAll(filepath.Dir(target), 0o777); err != nil {
		return err
	}
	// Beside the target so that renaming works, and unique so that nothing left over is merged in.
	work, err := os.MkdirTemp(filepath.Dir(target), "."+shared.CLIName+"-")
	if err != nil {
		return err
	}
	fresh, old := filepath.Join(work, "new"), filepath.Join(work, "old")
	keepWork := false
	defer func() {
		// Never deleted while it holds the only copy of the old folder.
		if !keepWork {
			err = errors.Join(err, os.RemoveAll(work))
		}
	}()
	if err := writeEntries(entries, fresh); err != nil {
		return err
	}
	keepWork, err = swap(fresh, target, old)
	return err
}

func writeEntries(entries []entry, root string) error {
	if err := os.Mkdir(root, 0o777); err != nil {
		return err
	}
	for _, e := range entries {
		var err error
		path := filepath.Join(root, e.path)
		switch {
		case e.dir:
			err = os.Mkdir(path, 0o777)
		case e.executable:
			err = os.WriteFile(path, e.content, 0o755)
		default:
			err = os.WriteFile(path, e.content, 0o644)
		}
		if err != nil {
			return err
		}
	}
	return nil
}

// swap moves fresh to target, the current target to old. stranded says old is now the only copy.
func swap(fresh, target, old string) (stranded bool, err error) {
	replacing := exists(target)
	if replacing {
		if err := os.Rename(target, old); err != nil {
			return false, err
		}
	}
	if err := os.Rename(fresh, target); err != nil {
		return replacing && os.Rename(old, target) != nil, err
	}
	return false, nil
}

func compareFile(content, target string) string {
	stat, err := os.Lstat(target)
	if err != nil {
		return absent
	}
	if stat.Mode().IsRegular() {
		if found, err := os.ReadFile(target); err == nil && string(found) == content {
			return same
		}
	}
	return different
}

func renderAgent(name string, item model.Item, harness string) (string, error) {
	text, err := repo.ItemText(item)
	if err != nil {
		return "", err
	}
	agent, err := repo.ParseAgent(name, string(text))
	if err != nil {
		return "", err
	}
	fields := []model.Field{{Key: "name", Value: name}, {Key: "description", Value: agent.Description}}
	for _, f := range agent.Settings[harness] {
		if f.Key != "name" && f.Key != "description" {
			fields = append(fields, f)
		}
	}
	yml, err := repo.ToYAML(fields)
	return "---\n" + yml + "---\n" + agent.Body, err
}

// place writes the target unless it already matches; a different one needs force.
func place(request model.InstallRequest, result model.InstallResult, state string, write func() error) (*model.InstallResult, error) {
	if !request.DryRun {
		result.Files, result.Executable, result.Removes = nil, nil, nil
	}
	if state == same {
		result.Status = "unchanged"
		return &result, nil
	}
	if state == different && !request.Force {
		return nil, model.Errorf(model.CodeConflict, "%s exists and differs; pass --force to replace it", result.Target)
	}
	if !request.DryRun {
		if err := write(); err != nil {
			return nil, err
		}
	}
	switch {
	case request.DryRun && state == absent:
		result.Status = "would_install"
	case request.DryRun:
		result.Status = "would_replace"
	case state == absent:
		result.Status, result.Note = "installed", newNote
	default:
		result.Status, result.Note = "replaced", newNote
	}
	return &result, nil
}

func pluginCommand(plugin model.PublishedPlugin, harness string) ([]string, error) {
	if plugin.Marketplace == "" {
		return []string{harness, "plugin", "install", plugin.Source}, nil
	}
	if harness == "omp" {
		return nil, model.Errorf(model.CodeUsage, "omp takes no marketplace at install; run: omp plugin marketplace add %s\nthen: omp plugin install %s",
			plugin.Marketplace, plugin.Source)
	}
	// With --marketplace, Claude takes the bare plugin name.
	name, _, _ := strings.Cut(plugin.Source, "@")
	return []string{harness, "plugin", "install", name, "--marketplace", plugin.Marketplace}, nil
}

// runHarness uses no shell and no stdin: a confirmation the harness asks for cannot be answered from here.
func runHarness(command []string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), installTimeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, command[0], command[1:]...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout, cmd.Stderr, cmd.WaitDelay = &stdout, &stderr, time.Second
	err := cmd.Run()
	var exit *exec.ExitError
	switch {
	case errors.Is(err, exec.ErrNotFound):
		return "", model.Errorf(model.CodeUnavailable, "%s: not found on PATH", command[0])
	case ctx.Err() != nil:
		slow := model.Errorf(model.CodeUnavailable, "%s: did not finish within %s", command[0], installTimeout)
		slow.Retryable = true
		return "", slow
	case errors.As(err, &exit):
		output := shared.Redact(strings.TrimSpace(stdout.String() + stderr.String()))
		if len(output) > outputTail {
			output = strings.ToValidUTF8(output[len(output)-outputTail:], "")
		}
		status := fmt.Sprint(exit.ExitCode())
		if exit.ExitCode() < 0 {
			status = exit.String()
		}
		return "", fmt.Errorf("%s failed (%s):\n%s", strings.Join(command, " "), status, output)
	case err != nil:
		return "", fmt.Errorf("%s: %w", command[0], err)
	}
	return stdout.String(), nil
}

// requireMarketplace: omp treats an unknown `name@x` as an npm package and runs its code,
// so the marketplace must be one it has.
func requireMarketplace(source string) error {
	_, marketplace, _ := strings.Cut(source, "@")
	output, err := runHarness([]string{"omp", "plugin", "marketplace", "list"})
	if err != nil {
		return err
	}
	for _, line := range strings.Split(output, "\n") {
		if fields := strings.Fields(line); len(fields) > 0 && (line[0] == ' ' || line[0] == '\t') && fields[0] == marketplace {
			return nil
		}
	}
	return model.Errorf(model.CodeUnavailable, "omp has no marketplace %q; add it with: omp plugin marketplace add <source>", marketplace)
}

func runPluginInstall(request model.InstallRequest, plugin model.PublishedPlugin) (*model.InstallResult, error) {
	if request.Force {
		return nil, model.Errorf(model.CodeUsage, "--force does not apply to a published plugin")
	}
	command, err := pluginCommand(plugin, request.Harness)
	if err != nil {
		return nil, err
	}
	if request.Harness == "omp" {
		if err := requireMarketplace(plugin.Source); err != nil {
			return nil, err
		}
	}
	result := &model.InstallResult{Context: request.ContextDir, Kind: request.Kind, Name: request.Name, For: request.Harness,
		Status: "ran", Command: command}
	if request.DryRun {
		result.DryRun, result.Status = true, "would_run"
		return result, nil
	}
	if _, err := runHarness(command); err != nil {
		return nil, err
	}
	result.Note = newNote
	return result, nil
}

// invalid is a stored file that cannot be used; unlike an unreadable one it has to be edited.
func invalid(file string, err error) error {
	return model.Errorf(model.CodeInvalidFile, "%s: %v", file, err)
}

func Install(request model.InstallRequest) (*model.InstallResult, error) {
	if err := repo.RequireWorkspaceFile(request.ContextDir); err != nil {
		return nil, err
	}
	item := repo.FindItem(request.ContextDir, request.Kind, request.Name)
	if item == nil {
		return nil, model.Errorf(model.CodeNotFound, "no %s %q. Run: %s %ss", request.Kind, request.Name, shared.CLIName, request.Kind)
	}
	switch request.Kind {
	case "agent":
		return installAgent(request, *item)
	case "plugin":
		return installPlugin(request, item)
	}
	return installFolder(request, filepath.Dir(item.Path))
}

func newResult(request model.InstallRequest, dir string) model.InstallResult {
	return model.InstallResult{Context: request.ContextDir, Kind: request.Kind, Name: request.Name, For: request.Harness, DryRun: request.DryRun,
		Target: filepath.Join(harnessDir(request.Harness), dir, request.Name)}
}

func installAgent(request model.InstallRequest, item model.Item) (*model.InstallResult, error) {
	content, err := renderAgent(request.Name, item, request.Harness)
	if err != nil {
		return nil, invalid(cmp.Or(item.Path, request.Name), err)
	}
	result := newResult(request, "agents")
	result.Target += model.MarkdownExt
	if stat, err := os.Lstat(result.Target); err == nil && stat.IsDir() {
		return nil, model.Errorf(model.CodeConflict, "%s is a directory; move it away first", result.Target)
	}
	// The record says what cstl last wrote: a file still equal to it was not edited, so a newer one may replace it.
	record := filepath.Join(filepath.Dir(result.Target), "."+shared.CLIName+"-"+request.Name)
	state := compareFile(content, result.Target)
	if state == different && untouched(result.Target, record) {
		request.Force = true
	}
	placed, err := place(request, result, state, func() error {
		if err := os.MkdirAll(filepath.Dir(result.Target), 0o777); err != nil {
			return err
		}
		return shared.WriteFileAtomically(result.Target, content)
	})
	if err != nil || request.DryRun {
		return placed, err
	}
	return placed, shared.WriteFileAtomically(record, checksum([]byte(content)))
}

func checksum(content []byte) string { return fmt.Sprintf("%x\n", sha256.Sum256(content)) }

// untouched says whether target is a plain file holding what the record was made of.
func untouched(target, record string) bool {
	written, err := os.ReadFile(record)
	if err != nil {
		return false
	}
	stat, err := os.Lstat(target)
	if err != nil || !stat.Mode().IsRegular() {
		return false
	}
	found, err := os.ReadFile(target)
	return err == nil && checksum(found) == string(written)
}

func installPlugin(request model.InstallRequest, item *model.Item) (*model.InstallResult, error) {
	text, err := os.ReadFile(item.Path)
	if err != nil {
		return nil, err
	}
	if item.Published {
		plugin, err := repo.ParsePublishedPlugin(string(text))
		if err != nil {
			return nil, invalid(item.Path, err)
		}
		return runPluginInstall(request, plugin)
	}
	if request.Harness != "claude" {
		return nil, model.Errorf(model.CodeUsage, "a stored plugin can only be installed for claude")
	}
	// Claude loads it under the manifest's name, so a wrong one could pose as another plugin.
	if _, err := repo.ParseManifest(request.Name, string(text)); err != nil {
		return nil, invalid(item.Path, err)
	}
	// A stored plugin is its whole folder, two levels above its manifest. Claude loads it from `skills/`.
	return installFolder(request, filepath.Dir(filepath.Dir(item.Path)))
}

func installFolder(request model.InstallRequest, source string) (*model.InstallResult, error) {
	files, err := snapshot(source, "")
	if err != nil {
		return nil, err
	}
	result := newResult(request, "skills")
	found, readable := readTarget(result.Target)
	describeChanges(&result, files, found)
	return place(request, result, compareFolders(files, result.Target, found, readable),
		func() error { return writeFolder(files, result.Target) })
}

// describeChanges fills in what would be written, what of it can run, and what would be lost.
func describeChanges(result *model.InstallResult, files, found []entry) {
	kept := map[string]bool{}
	result.Files = []string{}
	for _, f := range files {
		kept[f.path] = true
		if f.dir {
			continue
		}
		result.Files = append(result.Files, f.path)
		if f.executable {
			result.Executable = append(result.Executable, f.path)
		}
	}
	for _, f := range found {
		if !kept[f.path] {
			result.Removes = append(result.Removes, f.path)
		}
	}
}
