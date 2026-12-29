package cli_test

import (
	"encoding/json"
	"fmt"
	"os"
	"slices"
	"strings"
	"sync"
	"testing"
)

type task struct {
	ID, Title, Status, Body string
	ClaimedBy               string `json:"claimed_by"`
	ClaimedAt               string `json:"claimed_at"`
	Apps                    []string
}

func (s *sandbox) task(args ...string) task {
	s.t.Helper()
	return decode[struct{ Task task }](s, append([]string{"task"}, args...)...).Task
}

type taskList struct {
	Tasks    []task
	Warnings []string
}

func (s *sandbox) taskIDs(args ...string) []string {
	s.t.Helper()
	ids := []string{}
	for _, task := range decode[taskList](s, append([]string{"tasks"}, args...)...).Tasks {
		ids = append(ids, task.ID)
	}
	return ids
}

func (s *sandbox) assertTasks(want []string, args ...string) {
	s.t.Helper()
	if got := s.taskIDs(args...); !slices.Equal(got, want) {
		s.t.Errorf("tasks %v = %v, want %v", args, got, want)
	}
}

// moved runs a status command and returns the tasks it says it moved.
func (s *sandbox) moved(args ...string) []string {
	s.t.Helper()
	answer := decode[struct {
		ChangedTasks []string `json:"changed_tasks"`
		ChangedApps  []string `json:"changed_apps"`
	}](s, args...)
	return append(answer.ChangedTasks, answer.ChangedApps...)
}

func TestTaskIsAddedWithTheNextID(t *testing.T) {
	s := newSandbox(t)
	added := s.task("add", "Add", "idempotency keys", "--app", "Orders", "--body", "Retries double charge")
	got := fmt.Sprint(added.ID, "|", added.Title, "|", added.Status, "|", added.Apps)
	if want := "T-1|Add idempotency keys|todo|[orders]"; got != want {
		t.Errorf("added %s, want %s", got, want)
	}
	if id := s.task("add", "Second").ID; id != "T-2" {
		t.Errorf("second task is %s", id)
	}
}

func TestTaskIsClaimedNotedAndClosed(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "Add idempotency keys", "--app", "orders", "--body", "Retries double charge")
	s.ok("task", "add", "Second")
	s.ok("task", "move", "T-1", "in_progress")
	s.fails("already in_progress", "task", "move", "T-1", "in_progress")
	s.assertTasks([]string{"T-2", "T-1"}) // listed in column order
	s.assertTasks([]string{"T-1"}, "--app", "orders")

	s.ok("task", "move", "T-1", "done", "--note", "PR 12")
	if body := s.task("T-1").Body; body != "Retries double charge\n- PR 12\n" {
		t.Errorf("body = %q", body)
	}
	s.assertTasks([]string{"T-2"})
	s.assertTasks([]string{"T-1"}, "--status", "done")
	s.assertTasks([]string{"T-2", "T-1"}, "--status", "all")
	assertContains(t, s.ok("search", "idempotency"), "tasks/T-1.md")
	assertContains(t, s.read("ctx/tasks/T-1.md"), "status: done")
}

func TestMovingAHandWrittenTaskKeepsWhatTheCommandDoesNotKnow(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/tasks/rotate-keys.md", "---\npriority: high\n---\n# Rotate keys\n")
	if title := s.task("move", "rotate-keys", "review").Title; title != "Rotate keys" {
		t.Errorf("title = %q", title)
	}
	assertContains(t, s.read("ctx/tasks/rotate-keys.md"), "priority: high", "# Rotate keys")
}

func TestBadTaskInputChangesNothing(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/secret.md", "# outside tasks\n")
	if out := s.ok("task", "../secret"); !strings.Contains(out, `"reason":"unknown_task"`) || strings.Contains(out, "outside tasks") {
		t.Errorf("task ../secret = %s", out)
	}
	s.failsAll([]mistake{
		{"no task", []string{"task", "move", "../secret", "done"}},
		{"no task", []string{"task", "move", "T-9", "done"}},
		{"Did you mean: orders", []string{"task", "add", "x", "--app", "ordres"}},
		{"title", []string{"task", "add", " "}},
		{"status must be one of", []string{"tasks", "--status", "open"}},
	})
	if s.exists("ctx/tasks/T-1.md") {
		t.Error("a refused add wrote a task")
	}
	if got := s.read("ctx/secret.md"); got != "# outside tasks\n" {
		t.Errorf("file outside tasks changed: %q", got)
	}
}

func TestBrokenTaskFileIsReported(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/tasks/bad.md", "---\nstatus: doing\n---\n")
	s.assertTasks([]string{"bad"})
	notes := decode[taskList](s, "tasks").Warnings
	if len(notes) == 0 || !strings.Contains(notes[0], "bad (doing)") {
		t.Errorf("warnings = %v", notes)
	}
	s.checkReports(`tasks/bad\.md.*status: must be one of`)
}

const teamWorkspace = "# team file\nrepos: {} # none yet\n"

// testingBoard has T-1 in a column of its own, "testing".
func testingBoard(t *testing.T) *sandbox {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", teamWorkspace)
	s.ok("task", "add", "first")
	s.ok("status", "add", "qa", "--before", "done")
	s.ok("task", "move", "T-1", "qa")
	if moved := s.moved("status", "rename", "qa", "testing"); !slices.Equal(moved, []string{"T-1"}) {
		t.Errorf("rename moved %v", moved)
	}
	return s
}

func TestTasksFollowChangesToTheBoard(t *testing.T) {
	s := testingBoard(t)
	if status := s.task("T-1").Status; status != "testing" {
		t.Errorf("status = %q", status)
	}
	s.fails("T-1 is in testing; add --to", "status", "remove", "testing")
	if moved := s.moved("status", "remove", "testing", "--to", "done"); !slices.Equal(moved, []string{"T-1"}) {
		t.Errorf("remove moved %v", moved)
	}
	s.assertTasks([]string{})
	s.ok("status", "edit", "done", "--open", "--before", "todo")
	s.assertTasks([]string{"T-1"})
	want := []string{"done", "todo", "in_progress", "review", "rejected"}
	if got := s.statusNames(); !slices.Equal(got, want) {
		t.Errorf("statuses = %v, want %v", got, want)
	}
	if status := s.task("add", "second").Status; status != "done" {
		t.Errorf("new task is in %q, want the first column", status)
	}
	assertContains(t, s.read("ctx/workspace.yml"), strings.TrimSpace(teamWorkspace))
}

func (s *sandbox) statusNames() (names []string) {
	s.t.Helper()
	for _, status := range decode[struct{ Statuses []struct{ Name string } }](s, "statuses").Statuses {
		names = append(names, status.Name)
	}
	return names
}

func TestBadStatusInputChangesNothing(t *testing.T) {
	s := testingBoard(t)
	before := s.read("ctx/workspace.yml")
	s.failsAll([]mistake{
		{"must match", []string{"status", "add", "All Done"}},
		{"must match", []string{"status", "add", "all"}},
		{"already exists", []string{"status", "add", "todo"}},
		{"needs --before", []string{"status", "edit", "todo"}},
		{"status must be one of", []string{"status", "remove", "qa"}},
	})
	if after := s.read("ctx/workspace.yml"); after != before {
		t.Errorf("workspace changed:\n%s", after)
	}
}

func TestEmptyWorkspaceFileCanBeExtended(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "")
	out := s.ok("status", "add", "blocked")
	var answer struct{ Statuses []map[string]any }
	if err := json.Unmarshal([]byte(out), &answer); err != nil || len(answer.Statuses) == 0 {
		t.Fatalf("status add: %v in %s", err, out)
	}
	last := answer.Statuses[len(answer.Statuses)-1]
	if last["name"] != "blocked" || last["closed"] != false {
		t.Errorf("last status = %v", last)
	}
}

func TestHandWrittenBoardWorks(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/workspace.yml", "statuses: [backlog, { name: shipped, closed: true }]\n")
	if status := s.task("add", "x").Status; status != "backlog" {
		t.Errorf("status = %q", status)
	}
	s.ok("task", "move", "T-1", "shipped")
	s.assertTasks([]string{})
	s.write("ctx/workspace.yml", "statuses: []\n")
	s.fails(`workspace\.yml: statuses: needs at least one`, "tasks")
}

// atOnce runs the commands in parallel processes and returns how many succeeded.
func (s *sandbox) atOnce(commands ...[]string) int {
	s.t.Helper()
	results := make([]result, len(commands))
	errs := make([]error, len(commands))
	var wg sync.WaitGroup
	for i, args := range commands {
		wg.Go(func() { results[i], errs[i] = s.exec(s.root, args...) })
	}
	wg.Wait()
	succeeded := 0
	for i, out := range results {
		if errs[i] != nil {
			s.t.Fatalf("cstl %v: %v", commands[i], errs[i])
		}
		if out.code == 0 {
			succeeded++
		}
	}
	return succeeded
}

func TestProcessesAtOnceGetDifferentIDsAndOnlyOneClaims(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	var claims, adds [][]string
	for i := range 5 {
		claims = append(claims, []string{"task", "move", "T-1", "in_progress"})
		adds = append(adds, []string{"task", "add", fmt.Sprint("more ", i)})
	}
	if n := s.atOnce(claims...); n != 1 {
		t.Errorf("%d processes claimed T-1", n)
	}
	if n := s.atOnce(adds...); n != 5 {
		t.Errorf("%d of 5 adds succeeded", n)
	}
	for n := 2; n <= 6; n++ {
		if file := fmt.Sprintf("ctx/tasks/T-%d.md", n); !s.exists(file) {
			t.Errorf("no %s", file)
		}
	}
}

func TestWriteIgnoresPlantedTempLink(t *testing.T) {
	s := newSandbox(t)
	s.task("add", "First")
	s.write("victim", "precious")
	s.symlink("victim", "ctx/tasks/.T-1.md.tmp")
	s.task("move", "T-1", "review")
	if got := s.read("victim"); got != "precious" {
		t.Errorf("victim = %q", got)
	}
	info, err := os.Lstat(s.abs("ctx/tasks/T-1.md"))
	if err != nil || !info.Mode().IsRegular() {
		t.Errorf("T-1.md is not a regular file: %v %v", info, err)
	}
}

func TestSymlinkedContextFilesAreNotRead(t *testing.T) {
	s := newSandbox(t)
	s.write("outside/adr.md", "# zebrafish decision\n")
	s.write("outside/z.md", "---\nname: z\ndescription: zebrafish app\n---\n")
	s.write("outside/x.md", "---\ntitle: zebrafish task\n---\n")
	s.mkdir("ctx/decisions")
	s.mkdir("ctx/tasks")
	s.symlink("outside/adr.md", "ctx/decisions/adr.md")
	s.symlink("outside/z.md", "ctx/apps/z.md")
	s.symlink("outside/x.md", "ctx/tasks/x.md")
	assertNoHit := func() {
		t.Helper()
		if out := s.ok("search", "zebrafish"); !strings.Contains(out, `"hits":[]`) {
			t.Errorf("search read through a link: %s", out)
		}
	}
	assertNoHit()
	s.checkReports(`decisions/adr\.md","message":"is a link`, `apps/z\.md","message":"is a link`,
		`tasks/x\.md","message":"is a link`)
	s.fails("is a link", "task", "x")

	// A linked directory is refused as a whole, also for writing.
	if err := os.RemoveAll(s.abs("ctx/tasks")); err != nil {
		t.Fatal(err)
	}
	s.symlink("outside", "ctx/tasks")
	assertNoHit()
	s.checkReports(`"file":"tasks","message":"is a link`)
	s.failsAll([]mistake{
		{"tasks: is a link", []string{"tasks"}},
		{"tasks: is a link", []string{"task", "add", "New"}},
		{"tasks: is a link", []string{"task", "move", "x", "review"}},
	})
	if s.exists("outside/T-1.md") {
		t.Error("a task was written outside the repo")
	}
}

func TestLinkedWorkspaceFileIsNeitherReadNorWritten(t *testing.T) {
	s := newSandbox(t)
	s.write("outside.yml", "repos:\n  zebrafish: { path: /tmp/zebrafish }\n")
	before := s.read("outside.yml")
	if err := os.Remove(s.abs("ctx/workspace.yml")); err != nil {
		t.Fatal(err)
	}
	s.symlink("outside.yml", "ctx/workspace.yml")
	s.checkReports(`"file":"workspace.yml","message":"is a link`)
	s.failsAll([]mistake{
		{"workspace.yml: is a link", []string{"roles"}},
		{"workspace.yml: is a link", []string{"role", "add", "x"}},
		{"workspace.yml: is a link", []string{"status", "add", "qa"}},
		{"workspace.yml: is a link", []string{"task", "add", "New"}},
	})
	info, err := os.Lstat(s.abs("ctx/workspace.yml"))
	if err != nil || info.Mode()&os.ModeSymlink == 0 || s.read("outside.yml") != before {
		t.Errorf("the link or its target changed: %v %v", info, err)
	}
}

func TestLinkedAppsDirectoryIsRefused(t *testing.T) {
	s := newSandbox(t)
	if err := os.Rename(s.abs("ctx/apps"), s.abs("outside")); err != nil {
		t.Fatal(err)
	}
	s.symlink("outside", "ctx/apps")
	if out := s.ok("apps"); !strings.Contains(out, `"apps":[]`) {
		t.Errorf("apps read through a link: %s", out)
	}
	s.checkReports(`"file":"apps","message":"is a link`)
	s.fails("apps: is a link", "role", "rename", "logs", "journal")
}

func TestContextDirectoryMayItselfBeALink(t *testing.T) {
	s := newSandbox(t)
	s.symlink("ctx", "linked")
	s.context = s.abs("linked")
	s.ok("check")
	assertContains(t, s.ok("apps"), `"name":"orders"`)
	s.task("add", "Through the link")
	s.task("move", "T-1", "review")
	s.ok("role", "add", "feature-flags")
	assertContains(t, s.read("ctx/tasks/T-1.md"), "status: review")
	assertContains(t, s.read("ctx/workspace.yml"), "feature-flags")
}

func TestClaimConflictNamesHolder(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	claimed := s.task("claim", "T-1", "--as", "ann")
	if claimed.Status != "in_progress" || claimed.ClaimedBy != "ann" || claimed.ClaimedAt == "" {
		t.Errorf("claimed = %+v", claimed)
	}
	s.fails("T-1 is claimed by ann", "task", "claim", "T-1", "--as", "bob")
	s.failsAll([]mistake{
		{"needs --as", []string{"task", "claim", "T-1"}},
		{"needs --as", []string{"task", "claim", "T-1", "--as", " "}},
		{"no task", []string{"task", "claim", "T-9", "--as", "bob"}},
	})
	assertContains(t, s.read("ctx/tasks/T-1.md"), "claimed_by: ann", "claimed_at: ")
	assertContains(t, s.ok("tasks"), `"claimed_by":"ann"`, `"claimed_at":"`)
	assertContains(t, s.ok("task", "T-1"), `"claimed_by":"ann"`)

	// Another column keeps the claimant, the first one frees the task.
	if got := s.task("move", "T-1", "review").ClaimedBy; got != "ann" {
		t.Errorf("claimed_by in review = %q", got)
	}
	if got := s.task("move", "T-1", "todo"); got.ClaimedBy != "" || got.ClaimedAt != "" {
		t.Errorf("back in todo = %+v", got)
	}
	if strings.Contains(s.read("ctx/tasks/T-1.md"), "claimed_") {
		t.Errorf("claim left in the file:\n%s", s.read("ctx/tasks/T-1.md"))
	}
	s.task("claim", "T-1", "--as", "bob")
	s.ok("status", "remove", "in_progress", "--to", "todo")
	if got := s.task("T-1").ClaimedBy; got != "" {
		t.Errorf("claimed_by after its column went to the first = %q", got)
	}
}

func TestClaimRetrySucceeds(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	first := s.task("claim", "T-1", "--as", "ann")
	before := s.read("ctx/tasks/T-1.md")
	if again := s.task("claim", "T-1", "--as", "ann"); again.Status != first.Status || again.ClaimedAt != first.ClaimedAt {
		t.Errorf("retry = %+v, first = %+v", again, first)
	}
	if s.read("ctx/tasks/T-1.md") != before {
		t.Error("the retry wrote the file")
	}
}

func TestClaimDoneTaskRefused(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	s.ok("task", "add", "second")
	s.ok("task", "move", "T-1", "done")
	s.fails("T-1 is done; only a task in todo can be claimed", "task", "claim", "T-1", "--as", "ann")
	// Not even by the one who did it.
	s.ok("task", "claim", "T-2", "--as", "ann")
	s.ok("task", "move", "T-2", "done")
	s.fails("T-2 is done", "task", "claim", "T-2", "--as", "ann")
	s.ok("status", "add", "solo", "--closed")
	for _, name := range []string{"todo", "in_progress", "review", "done", "rejected"} {
		s.ok("status", "remove", name, "--to", "solo")
	}
	s.ok("task", "add", "third")
	s.fails("needs a second column", "task", "claim", "T-3", "--as", "ann")
}

func TestMoveFromMismatch(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	s.fails("T-1 is todo, not review", "task", "move", "T-1", "done", "--from", "review")
	if got := s.task("T-1").Status; got != "todo" {
		t.Errorf("status = %q", got)
	}
	if got := s.task("move", "T-1", "done", "--from", "todo").Status; got != "done" {
		t.Errorf("status = %q", got)
	}
}

func TestWritesLockAcrossIndexes(t *testing.T) {
	s := newSandbox(t)
	s.ok("task", "add", "first")
	other := *s
	other.db = s.abs("other.db")
	other.ok("apps")
	codes := make([]int, 30)
	var wg sync.WaitGroup
	for i := range codes {
		wg.Go(func() {
			from := []*sandbox{s, &other}[i%2]
			out, err := from.exec(s.root, "task", "claim", "T-1", "--as", fmt.Sprint("agent-", i))
			if codes[i] = out.code; err != nil {
				codes[i] = -1
			}
		})
	}
	wg.Wait()
	winners := 0
	for _, code := range codes {
		if code == 0 {
			winners++
		}
	}
	if winners != 1 {
		t.Errorf("%d winners: %v", winners, codes)
	}
}
