package cli_test

import (
	"os/exec"
	"path/filepath"
	"testing"

	"constellation/internal/model"
)

func TestVerifyCommand(t *testing.T) {
	s := newSandbox(t)
	s.write("ctx/apps/probe.md", "---\nname: probe\nconnections:\n"+
		"  - { role: logs, connector: c, read_only_commands: [\"echo hi\", \"curl -H 'Authorization: Bearer LEAKtoken3' http://h\"] }\n---\n")
	listed := s.ok("verify", "probe")
	assertContains(t, listed, `{"app":"probe","commands":[{"command":"echo hi","role":"logs","runnable":true,"run":"cstl verify run 'probe' 'echo hi'"},`,
		`Bearer [redacted]`, `"runnable":false,"why":`)
	ran := decode[model.VerifyRun](s, "verify", "run", "probe", "echo hi")
	if !ran.OK || ran.Output != "hi\n" || ran.Command != "echo hi" {
		t.Errorf("run = %+v", ran)
	}
	assertContains(t, s.ok("verify", "nobody"), `"found":false`)
	pasted(t, s)
	s.failsAll([]mistake{
		{`records no such command`, []string{"verify", "run", "probe", "echo bye"}},
		{`cannot be run`, []string{"verify", "run", "probe", "curl -H 'Authorization: Bearer LEAKtoken3' http://h"}},
		{`no app`, []string{"verify", "run", "nobody", "echo hi"}},
		{`command comes first`, []string{"verify", "--context", s.context, "run", "probe", "echo hi"}},
		{`wrong number of arguments`, []string{"verify", "run", "probe", "echo", "hi"}},
	})
}

// The invocation `verify` gives, pasted into a shell, runs the record and nothing the record spells out.
func pasted(t *testing.T, s *sandbox) {
	command := `echo '$(touch pwned)' '"; touch pwned; "'`
	s.write("ctx/apps/quotes.md", "---\nname: quotes\nconnections:\n"+
		"  - role: logs\n    connector: c\n    read_only_commands:\n      - |-\n        "+command+"\n---\n")
	listed := decode[model.VerifyList](s, "verify", "quotes", "--context", s.context)
	if len(listed.Commands) != 1 || !listed.Commands[0].Runnable {
		t.Fatalf("listed = %+v", listed)
	}
	shell := exec.Command("sh", "-c", listed.Commands[0].Run)
	shell.Dir = s.root
	shell.Env = []string{"PATH=" + filepath.Dir(binary) + ":" + s.path, "HOME=" + s.root, "CSTL_DB=" + s.db}
	out, err := shell.CombinedOutput()
	if err != nil {
		t.Fatalf("%s: %v: %s", listed.Commands[0].Run, err, out)
	}
	assertContains(t, string(out), `"output":"$(touch pwned) \"; touch pwned; \"\n"`)
	if s.exists("pwned") {
		t.Error("the pasted line ran what the record quotes")
	}
}
