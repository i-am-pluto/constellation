package learn_test

import (
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"constellation/internal/model"
	"constellation/internal/service/learn"
)

// newHome is an empty home that every harness directory resolves into.
func newHome(t *testing.T) string {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	for _, name := range []string{"CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR"} {
		t.Setenv(name, "")
	}
	return home
}

func write(t *testing.T, path, content string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

// encode is one transcript line.
func encode(t *testing.T, value any) string {
	t.Helper()
	out, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return string(out) + "\n"
}

// ran is a Claude Code transcript line of one Bash call.
func ran(t *testing.T, command string) string {
	return encode(t, map[string]any{"message": map[string]any{"content": []any{
		map[string]any{"type": "tool_use", "name": "Bash", "input": map[string]any{"command": command}},
	}}})
}

// codexRan is a Codex rollout line of one shell call.
func codexRan(t *testing.T, command string) string {
	return encode(t, map[string]any{"type": "response_item", "payload": map[string]any{
		"type": "function_call", "name": "shell", "arguments": encode(t, map[string]any{"command": command})}})
}

// piRan is an omp or pi transcript line of one bash call.
func piRan(t *testing.T, command string) string {
	return encode(t, map[string]any{"type": "message", "message": map[string]any{"role": "assistant", "content": []any{
		map[string]any{"type": "toolCall", "name": "bash", "arguments": map[string]any{"command": command}},
	}}})
}

func claude(home string) string { return filepath.Join(home, ".claude/projects/-repo/s.jsonl") }

func scan(t *testing.T, req model.ScanRequest) model.ScanAnswer {
	t.Helper()
	answer, err := learn.Scan(req)
	if err != nil {
		t.Fatal(err)
	}
	return answer
}

func commands(answer model.ScanAnswer) []string {
	out := []string{}
	for _, c := range answer.Commands {
		out = append(out, c.Command)
	}
	slices.Sort(out)
	return out
}

func expect(t *testing.T, answer model.ScanAnswer, want ...string) {
	t.Helper()
	slices.Sort(want)
	if got := commands(answer); !slices.Equal(got, want) {
		t.Errorf("commands = %q, want %q", got, want)
	}
}

func TestScanKeepsTheWholeQuotedSSHCommand(t *testing.T) {
	home := newHome(t)
	spark := `ssh spark-edge "spark-shell -i /tmp/q.scala --conf a=b | tail -5; echo done"`
	write(t, claude(home), ran(t, "cd /x && "+spark))
	arguments := encode(t, map[string]any{"command": []string{"bash", "-lc", spark}})
	write(t, filepath.Join(home, ".codex/sessions/2027/01/01/rollout.jsonl"),
		encode(t, map[string]any{"type": "response_item", "payload": map[string]any{"type": "function_call", "name": "shell", "arguments": arguments}}))
	answer := scan(t, model.ScanRequest{})
	expect(t, answer, spark)
	if c := answer.Commands[0]; c.Count != 2 || !slices.Equal(c.Sources, []string{"claude", "codex"}) {
		t.Errorf("command = %+v", c)
	}
}

func TestScanSplitsOnlyOutsideQuotes(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ran(t, "kubectl get pods | grep x; curl -s 'http://h/a;b|c&&d' && helm list ||gh run list\n"+
		"ssh h 'ps aux | grep java'")+
		ran(t, "docker compose \\\n    -f a.yml \\\n    logs api")+
		ran(t, "echo \"then; ssh nowhere\"")+
		ran(t, "echo Don't restart it.\naws s3 ls s3://b"))
	expect(t, scan(t, model.ScanRequest{}), "kubectl get pods", "curl -s 'http://h/a;b|c&&d'", "helm list", "gh run list",
		"ssh h 'ps aux | grep java'", "docker compose -f a.yml logs api", "aws s3 ls s3://b")
}

func TestScanSkipsAnEnvPrefix(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ran(t, `AWS_PROFILE=prod REGION="eu west" aws s3 ls`)+ran(t, "MYSQL_PWD=Zq9xx mysql -h db")+
		ran(t, "PGPASSWORD=Zq9xx psql -h db"))
	answer := scan(t, model.ScanRequest{})
	expect(t, answer, "aws s3 ls")
	if answer.Dropped != 2 {
		t.Errorf("dropped = %d", answer.Dropped)
	}
}

func TestScanDropsSignedURLWebhookAndLoginPassword(t *testing.T) {
	for name, command := range map[string]string{
		"signed url":     "curl 'https://b.s3.amazonaws.com/k?X-Amz-Signature=" + "Zq9xx'",
		"sas url":        "curl 'https://a.blob.core.windows.net/c?sv=1&sig=" + "Zq9xx'",
		"slack":          "curl -d x https://hooks.slack.com/services/" + "T000/B000/Zq9xx",
		"discord":        "curl -d x https://discord.com/api/webhooks/" + "1/Zq9xx",
		"docker login":   "docker login -u ci -p Zq9xx registry.example",
		"helm login":     "helm registry login r.example -u ci -pZq9xx",
		"sshpass":        "ssh jump 'sshpass -p Zq9xx ssh inner'",
		"mysql":          "mysql -uroot -pZq9xx -h db",
		"mongosh":        "mongosh -u admin -p Zq9xx",
		"redis":          "redis-cli -h cache -a Zq9xx ping",
		"user pass":      "curl -u admin:Zq9xx http://h",
		"proxy user":     "curl -x http://p:1 --proxy-user admin:Zq9xx http://h",
		"long user flag": "curl --user=admin:Zq9xx http://h",
		"cookie header":  "curl -H 'Cookie: sid=Zq9xx' http://h",
		"cookie flag":    "curl -b sid=Zq9xx http://h",
		"ntfy":           "curl -d done ntfy.sh/" + "Zq9xx",
		"token":          "gh auth login --with-token ghp_" + "Zq9xxZq9xxZq9xxZq9xx",
		"later line":     "ssh h \"cd /srv\nexport API_TOKEN=Zq9xx\"",
		"continued":      "docker login \\\n -u ci \\\n -p Zq9xx",
		"aws configure":  "aws configure set aws_secret_access_key Zq9xx",
		"gh body":        "gh secret set NAME --body Zq9xx",
		"gh short body":  "gh secret set NAME -b Zq9xx",
		"quoted pass":    "curl -u admin:'Zq9xx' http://h",
		"escaped quotes": `ssh h "curl -u \"admin:Zq9xx\" http://h"`,
		"empty user":     "curl -u :Zq9xx https://h",
		"mysql pwd":      `ssh db "MYSQL_PWD=Zq9xx mysql -h db"`,
		"redis auth":     `ssh h "REDISCLI_AUTH=Zq9xx redis-cli ping"`,
		"mariadb":        "docker exec db mariadb -uroot -pZq9xx",
		"body first":     "gh secret set --body Zq9xx NAME",
		"short first":    "gh secret set -b Zq9xx NAME",
		"aws set option": "aws configure set --profile prod aws_secret_access_key Zq9xx",
		"aws option set": "aws configure --profile prod set aws_secret_access_key Zq9xx",
		"in container":   "docker exec solr solr status -u solr:Zq9xx",
		"image user":     "docker run --rm ghcr.io/orange-opensource/hurl --user admin:Zq9xx t.hurl",
		"docker host":    `ssh docker-01 "uv run sync --user admin:Zq9xx"`,
		"quiet image":    "docker run --rm --quiet curlimages/curl -u admin:Zq9xx http://h",
		"quoted option":  `docker run -e "CURL_OPTS=-s -u admin:Zq9xx" img`,
		"sudo":           "sudo curl -u admin:Zq9xx http://h",
		"env wrapper":    "env MYSQL_PWD=Zq9xx mysql -h db",
		"heredoc":        "mysql -h db <<EOF\nSET PASSWORD='Zq9xx';\nEOF",
		"piped heredoc":  "cat <<EOF | mysql -h db\nSET PASSWORD='Zq9xx';\nEOF",
		"open heredoc":   "curl http://h -d \"user=ci\npassword=Zq9xx $(cat <<EOF\nnote\nEOF)\"",
		"huge heredoc":   "psql -h db <<EOF\n" + strings.Repeat("-- row\n", 20000) + "SET PASSWORD='Zq9xx';\nEOF",
	} {
		t.Run(name, func(t *testing.T) {
			home := newHome(t)
			write(t, claude(home), ran(t, command))
			if !strings.Contains(command, "<<") {
				write(t, filepath.Join(home, ".bash_history"), command+"\n")
			}
			answer := scan(t, model.ScanRequest{})
			out, err := json.Marshal(answer)
			if err != nil {
				t.Fatal(err)
			}
			if strings.Contains(string(out), "Zq9") || answer.Dropped == 0 {
				t.Errorf("scan = %s", out)
			}
		})
	}
}

func TestScanKeepsHarmlessTokenMentions(t *testing.T) {
	home := newHome(t)
	kept := []string{
		"kubectl get secret -n shop", `curl -H "Authorization: Bearer $TOKEN" https://h/x`, "docker run -p 80:80 nginx",
		"docker run -u 1000:1000 alpine id", `docker run -u "$(id -u):$(id -g)" alpine id`, "ssh -p 2222 me@login.example uptime",
		"mysql -h db -P 3306 -p shop", "journalctl -u api.service -n 50",
		`curl -u "$USER:$TOKEN" https://h`, "docker run -u node:node alpine id", "docker run --name mysql -p3306:3306 mysql",
		"ssh login -p 2222", "curl 'https://h/files?signature={signature}'",
	}
	var lines string
	for _, command := range kept {
		lines += ran(t, command)
	}
	write(t, claude(home), lines)
	answer := scan(t, model.ScanRequest{})
	expect(t, answer, kept...)
	if answer.Dropped != 0 {
		t.Errorf("dropped = %d", answer.Dropped)
	}
}

func TestScanReadsOnlyChosenSources(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ran(t, "ssh claude uptime"))
	write(t, filepath.Join(home, ".codex/sessions/r.jsonl"), codexRan(t, "ssh codex uptime"))
	write(t, filepath.Join(home, ".omp/agent/sessions/p/s.jsonl"), piRan(t, "ssh omp uptime"))
	write(t, filepath.Join(home, ".pi/agent/sessions/p/s.jsonl"), piRan(t, "ssh pi uptime"))
	write(t, filepath.Join(home, ".zsh_history"), ": 1700000000:0;ssh zsh uptime\nls\n")
	write(t, filepath.Join(home, ".bash_history"), "#1700000000\nssh bash \\\n  uptime\n")
	expect(t, scan(t, model.ScanRequest{Sources: []string{"codex", "shell"}}),
		"ssh codex uptime", "ssh zsh uptime", "ssh bash uptime")
	expect(t, scan(t, model.ScanRequest{Sources: []string{"omp", "pi"}}), "ssh omp uptime", "ssh pi uptime")
	expect(t, scan(t, model.ScanRequest{Match: "claude"}), "ssh claude uptime")

	moved := t.TempDir()
	t.Setenv("CLAUDE_CONFIG_DIR", moved)
	t.Setenv("CODEX_HOME", moved)
	write(t, filepath.Join(moved, "projects/p/s.jsonl"), ran(t, "ssh moved-claude uptime"))
	write(t, filepath.Join(moved, "sessions/r.jsonl"), codexRan(t, "ssh moved-codex uptime"))
	expect(t, scan(t, model.ScanRequest{Sources: []string{"claude"}}), "ssh moved-claude uptime")
	expect(t, scan(t, model.ScanRequest{Sources: []string{"codex"}}), "ssh moved-codex uptime")
	t.Setenv("PI_CODING_AGENT_DIR", moved)
	expect(t, scan(t, model.ScanRequest{Sources: []string{"pi"}}), "ssh moved-codex uptime")
}

func TestScanWithNoHistoryAnswersEmpty(t *testing.T) {
	newHome(t)
	out, err := json.Marshal(scan(t, model.ScanRequest{}))
	if err != nil {
		t.Fatal(err)
	}
	if want := `{"commands":[],"dropped":0,"skipped_lines":0,"truncated":false}`; string(out) != want {
		t.Errorf("scan = %s, want %s", out, want)
	}
}

func TestScanSurvivesOversizeAndBrokenLines(t *testing.T) {
	home := newHome(t)
	huge := `{"text":"ssh huge uptime ` + strings.Repeat("x", 9<<20) + `"}` + "\n"
	long := ran(t, "ssh long uptime\n"+strings.Repeat("y", 200<<10))
	write(t, claude(home), huge+"{\"type\":\"tool_use\",\"command\":\"ssh broken\n"+long+strings.TrimSuffix(ran(t, "ssh last uptime"), "\n"))
	answer := scan(t, model.ScanRequest{})
	expect(t, answer, "ssh long uptime", "ssh last uptime")
	if answer.SkippedLines != 2 {
		t.Errorf("skipped_lines = %d", answer.SkippedLines)
	}
}

func TestScanAnswersTheMostRunFirstAndAtMost150(t *testing.T) {
	home := newHome(t)
	var history strings.Builder
	for i := range 160 {
		history.WriteString("ssh host" + strconv.Itoa(i) + " uptime\n")
	}
	history.WriteString("ssh host99 uptime\n")
	write(t, filepath.Join(home, ".bash_history"), history.String())
	answer := scan(t, model.ScanRequest{})
	if len(answer.Commands) != 150 || !answer.Truncated || answer.Commands[0].Command != "ssh host99 uptime" {
		t.Errorf("%d commands, truncated %v, first %+v", len(answer.Commands), answer.Truncated, answer.Commands[0])
	}
}

func TestScanSeesThroughWrappers(t *testing.T) {
	for in, want := range map[string]string{
		"sudo -u postgres psql -l":                   "psql -l",
		"timeout -k 5 30 kubectl get pods":           "kubectl get pods",
		"env A=1 aws s3 ls":                          "aws s3 ls",
		"time nohup curl http://h":                   "curl http://h",
		"if x; then ssh h uptime; fi":                "ssh h uptime",
		"for i in 1; do gh run list; done":           "gh run list",
		"/usr/bin/ssh h uptime":                      "ssh h uptime",
		"POD=$(kubectl get pods -o name)":            "kubectl get pods -o name",
		`OUT="$(ssh h date)"`:                        "ssh h date",
		"sudo -E env B=2 rsync -a x h:/srv/x":        "rsync -a x h:/srv/x",
		"TAG=$(git rev-parse HEAD) docker build .":   "docker build .",
		`KUBECONFIG="$(pwd)/k.yml" kubectl get pods`: "kubectl get pods",
		"X=$(kubectl get ns) ssh h uptime":           "ssh h uptime",
	} {
		t.Run(in, func(t *testing.T) {
			home := newHome(t)
			write(t, claude(home), ran(t, in))
			expect(t, scan(t, model.ScanRequest{}), want)
		})
	}
}

func TestScanSkipsHeredocBodies(t *testing.T) {
	for name, c := range map[string]struct {
		in   string
		want []string
	}{
		"body":         {"cat <<'EOF' > f\nssh no uptime\nEOF\nssh yes uptime", []string{"ssh yes uptime"}},
		"tabs":         {"cat <<-EOF\n\tssh no uptime\n\tEOF\nssh yes uptime", []string{"ssh yes uptime"}},
		"on stdin":     {"ssh h bash <<EOF\ncurl http://no\nEOF\ngh run list", []string{"ssh h bash <<EOF", "gh run list"}},
		"quoted":       {"ssh h 'cat <<EOF'\nssh yes uptime", []string{"ssh h 'cat <<EOF'", "ssh yes uptime"}},
		"mentioned":    {"echo \"<<EOF\"\nssh yes uptime", []string{"ssh yes uptime"}},
		"substitution": {"git commit -m \"$(cat <<'EOF'\nDon't run\nssh no uptime\nEOF\n)\"\nssh yes uptime", []string{"ssh yes uptime"}},
		"never closed": {"cat <<EOF\nssh no uptime", nil},
		"shift":        {"echo $((1<<n))\nssh yes uptime", []string{"ssh yes uptime"}},
		"spaced shift": {"echo $(( 1 << n ))\nssh yes uptime", []string{"ssh yes uptime"}},
		"comment":      {"ls # uses <<EOF here\nssh yes uptime", []string{"ssh yes uptime"}},
	} {
		t.Run(name, func(t *testing.T) {
			home := newHome(t)
			write(t, claude(home), ran(t, c.in))
			expect(t, scan(t, model.ScanRequest{}), c.want...)
		})
	}
}

func TestScanReadsOnlyToolCalls(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ran(t, "ls")+
		encode(t, map[string]any{"message": map[string]any{"content": "ssh prose uptime"}})+
		encode(t, map[string]any{"message": map[string]any{"content": []any{
			map[string]any{"type": "text", "text": "run `x`:\nssh text uptime"},
			map[string]any{"type": "tool_result", "content": "ssh output uptime"},
			map[string]any{"type": "tool_use", "id": "w", "name": "Write", "input": map[string]any{"content": "ssh file uptime", "command": "ssh file uptime"}},
		}}}))
	answer := scan(t, model.ScanRequest{})
	expect(t, answer)
	if answer.Unrecognized != nil {
		t.Errorf("unrecognized = %q", answer.Unrecognized)
	}
}

func TestScanCountsACallOnce(t *testing.T) {
	home := newHome(t)
	line := encode(t, map[string]any{"message": map[string]any{"content": []any{
		map[string]any{"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": map[string]any{"command": "ssh h uptime"}},
	}}})
	write(t, claude(home), line)
	write(t, filepath.Join(home, ".claude/projects/-repo/resumed.jsonl"), line)
	answer := scan(t, model.ScanRequest{})
	if len(answer.Commands) != 1 || answer.Commands[0].Count != 1 {
		t.Errorf("commands = %+v", answer.Commands)
	}
}

func TestScanReadsEachFormat(t *testing.T) {
	item := func(payload map[string]any) map[string]any {
		return map[string]any{"type": "response_item", "payload": payload}
	}
	call := func(block map[string]any) map[string]any {
		return map[string]any{"type": "message", "message": map[string]any{"content": []any{block}}}
	}
	args := func(v any) string { return strings.TrimSpace(encode(t, v)) }
	argv := []string{"ssh", "h", "ps | grep x"}
	const joined = "ssh h 'ps | grep x'"
	for name, c := range map[string]struct {
		source, dir string
		line        map[string]any
		want        string
	}{
		"claude":       {"claude", ".claude/projects/p", call(map[string]any{"type": "tool_use", "name": "Bash", "input": map[string]any{"command": "ssh h uptime"}}), "ssh h uptime"},
		"codex argv":   {"codex", ".codex/sessions", item(map[string]any{"type": "function_call", "name": "shell", "arguments": args(map[string]any{"command": argv})}), joined},
		"codex cmd":    {"codex", ".codex/sessions", item(map[string]any{"type": "function_call", "name": "exec_command", "arguments": args(map[string]any{"cmd": "ssh h uptime"})}), "ssh h uptime"},
		"codex custom": {"codex", ".codex/sessions", item(map[string]any{"type": "custom_tool_call", "name": "shell", "input": "ssh h uptime"}), "ssh h uptime"},
		"codex local":  {"codex", ".codex/sessions", item(map[string]any{"type": "local_shell_call", "action": map[string]any{"command": []string{"bash", "-lc", "ssh h uptime"}}}), "ssh h uptime"},
		"omp":          {"omp", ".omp/agent/sessions/p", call(map[string]any{"type": "toolCall", "name": "bash", "arguments": map[string]any{"command": "ssh h uptime"}}), "ssh h uptime"},
		"pi argv":      {"pi", ".pi/agent/sessions/p", call(map[string]any{"type": "toolCall", "name": "bash", "arguments": map[string]any{"command": argv}}), joined},
	} {
		t.Run(name, func(t *testing.T) {
			home := newHome(t)
			write(t, filepath.Join(home, c.dir, "s.jsonl"), encode(t, c.line))
			answer := scan(t, model.ScanRequest{Sources: []string{c.source}})
			expect(t, answer, c.want)
		})
	}
}

func TestScanNamesUnrecognizedSources(t *testing.T) {
	home := newHome(t)
	write(t, filepath.Join(home, ".codex/sessions/r.jsonl"), encode(t, map[string]any{"type": "made_up", "text": "ssh h uptime"}))
	write(t, claude(home), ran(t, "ls"))
	if got := scan(t, model.ScanRequest{}).Unrecognized; !slices.Equal(got, []string{"codex"}) {
		t.Errorf("unrecognized = %q", got)
	}
}

// ranIn is a Claude Code call made in dir at a time.
func ranIn(t *testing.T, dir, time, command string) string {
	return encode(t, map[string]any{"cwd": dir, "timestamp": time, "message": map[string]any{"content": []any{
		map[string]any{"type": "tool_use", "name": "Bash", "input": map[string]any{"command": command}},
	}}})
}

// repos are a checkout with a directory and a linked worktree of it, under home.
func repos(t *testing.T, home string) (repo, below, worktree string) {
	t.Helper()
	repo, worktree = filepath.Join(home, "code/a"), filepath.Join(home, "code/a-wt")
	below = filepath.Join(repo, "sub")
	write(t, filepath.Join(below, "f"), "")
	write(t, filepath.Join(repo, ".git/worktrees/wt/commondir"), "../..\n")
	write(t, filepath.Join(worktree, ".git"), "gitdir: "+filepath.Join(repo, ".git/worktrees/wt")+"\n")
	return repo, below, worktree
}

func TestScanReportsReposAndLastDate(t *testing.T) {
	home := newHome(t)
	_, below, worktree := repos(t, home)
	write(t, claude(home), ranIn(t, below, "2027-01-01T10:00:00Z", "ssh h uptime")+
		ranIn(t, worktree, "2026-12-01T10:00:00Z", "ssh h uptime")+
		ranIn(t, filepath.Join(home, "code/gone"), "2026-11-01T10:00:00Z", "ssh h uptime"))
	c := scan(t, model.ScanRequest{}).Commands[0]
	if !slices.Equal(c.Repos, []string{"~/code/a", "~/code/gone"}) || c.Last != "2027-01-01" || c.Count != 3 {
		t.Errorf("command = %+v", c)
	}
}

func TestScanFiltersByRepo(t *testing.T) {
	home := newHome(t)
	repo, below, _ := repos(t, home)
	write(t, claude(home), ranIn(t, below, "", "ssh mine uptime")+ranIn(t, filepath.Join(home, "other"), "", "ssh other uptime")+
		ran(t, "ssh nowhere uptime"))
	write(t, filepath.Join(home, ".bash_history"), "ssh shell uptime\n")
	for _, name := range []string{"~/code/a", repo + "/"} {
		expect(t, scan(t, model.ScanRequest{Repos: []string{name}}), "ssh mine uptime", "ssh shell uptime")
	}
	expect(t, scan(t, model.ScanRequest{Repos: []string{"~/code/a"}, Sources: []string{"claude"}}), "ssh mine uptime")
}

func TestScanSince(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ranIn(t, home, "2026-06-30T23:00:00Z", "ssh old uptime")+
		ranIn(t, home, "2026-07-01T01:00:00Z", "ssh new uptime")+ran(t, "ssh undated uptime"))
	write(t, filepath.Join(home, ".bash_history"), "ssh bash-undated uptime\n#1700000000\nssh bash-old uptime\n#1800000000\nssh bash-new uptime\n")
	write(t, filepath.Join(home, ".zsh_history"), ": 1700000000:0;ssh zsh-old uptime\n: 1800000000:0;ssh zsh-new uptime\nssh zsh-undated uptime\n")
	expect(t, scan(t, model.ScanRequest{Since: "2026-07-01"}), "ssh new uptime", "ssh bash-new uptime", "ssh zsh-new uptime")
}

func TestReposListsNoCommandText(t *testing.T) {
	home := newHome(t)
	_, below, _ := repos(t, home)
	other := filepath.Join(home, "b")
	write(t, claude(home), ranIn(t, other, "2027-01-01T10:00:00Z", "ssh h uptime")+
		ranIn(t, below, "2026-12-01T10:00:00Z", "ssh h uptime; gh run list")+
		ranIn(t, below, "2026-12-02T10:00:00Z", "curl -u admin:Zq9xx http://h"))
	write(t, filepath.Join(home, ".bash_history"), "ssh shell uptime\n")
	answer, err := learn.Repos(model.ScanRequest{})
	if err != nil {
		t.Fatal(err)
	}
	out, err := json.Marshal(answer)
	if err != nil {
		t.Fatal(err)
	}
	want := `{"repos":[{"repo":"~/code/a","commands":2,"last":"2026-12-01"},{"repo":"~/b","commands":1,"last":"2027-01-01"}],"dropped":1,"skipped_lines":0}`
	if string(out) != want {
		t.Errorf("repos = %s, want %s", out, want)
	}
}

func TestScanKeepsDifferentCallsThatShareAnID(t *testing.T) {
	home := newHome(t)
	call := func(command string) string {
		return encode(t, map[string]any{"message": map[string]any{"content": []any{
			map[string]any{"type": "toolCall", "id": "functions.bash:0", "name": "bash", "arguments": map[string]any{"command": command}},
		}}})
	}
	write(t, filepath.Join(home, ".pi/agent/sessions/p/a.jsonl"), call("ssh a uptime"))
	write(t, filepath.Join(home, ".pi/agent/sessions/p/b.jsonl"), call("ssh b uptime"))
	expect(t, scan(t, model.ScanRequest{Sources: []string{"pi"}}), "ssh a uptime", "ssh b uptime")
}

func TestScanSinceStillNamesAnUnrecognizedSource(t *testing.T) {
	home := newHome(t)
	old := filepath.Join(home, ".codex/sessions/old.jsonl")
	write(t, old, codexRan(t, "ssh old uptime"))
	then := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	if err := os.Chtimes(old, then, then); err != nil {
		t.Fatal(err)
	}
	write(t, filepath.Join(home, ".codex/sessions/new.jsonl"), encode(t, map[string]any{"type": "made_up"}))
	if got := scan(t, model.ScanRequest{Since: "2026-07-01"}).Unrecognized; !slices.Equal(got, []string{"codex"}) {
		t.Errorf("unrecognized = %q", got)
	}
}

// Many heredocs whose quote never closes must not rescan the text for each.
func TestScanReadsManyOpenHeredocsQuickly(t *testing.T) {
	home := newHome(t)
	write(t, claude(home), ran(t, strings.Repeat("ssh h \"$(cat <<E\n", 100000)))
	start := time.Now()
	scan(t, model.ScanRequest{})
	if took := time.Since(start); took > 5*time.Second {
		t.Errorf("took %s", took)
	}
}

func TestScanUnwrapsAShellInArgv(t *testing.T) {
	home := newHome(t)
	argv := func(args ...string) string {
		return encode(t, map[string]any{"type": "response_item", "payload": map[string]any{
			"type": "local_shell_call", "action": map[string]any{"command": args}}})
	}
	write(t, filepath.Join(home, ".codex/sessions/r.jsonl"),
		argv("bash", "-l", "-c", "ssh a uptime")+
			argv("timeout", "60", "/bin/bash", "-lc", "ssh b uptime")+
			argv("ssh", "h", "bash", "-c", "uptime")+
			argv("env", "MYSQL_PWD=Zq9xx", "bash", "-c", "mysql -h db"))
	answer := scan(t, model.ScanRequest{})
	expect(t, answer, "ssh a uptime", "ssh b uptime", "ssh h bash -c uptime")
	if answer.Dropped != 1 {
		t.Errorf("dropped = %d", answer.Dropped)
	}
}

func TestScanRedactsRepoNames(t *testing.T) {
	home := newHome(t)
	token := "ghp_" + "Zq9xxZq9xxZq9xxZq9xx"
	write(t, claude(home), ranIn(t, filepath.Join(home, "tmp", token), "", "ssh h uptime"))
	out, err := json.Marshal(scan(t, model.ScanRequest{}))
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(out), "Zq9") {
		t.Errorf("scan = %s", out)
	}
}
