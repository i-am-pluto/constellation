package query_test

import (
	"os"
	"path/filepath"
	"testing"

	"constellation/internal/model"
	. "constellation/internal/service/query"
	"constellation/internal/service/workspace"
	"constellation/internal/store/repo"
)

// hub is a context whose app `hub` lists these skill entries, written as the inside of a map, on its logs connection.
func hub(t *testing.T, entries ...string) *Index {
	t.Helper()
	text := "---\nname: hub\nconnections:\n  - role: logs\n    connector: l\n    skills:\n"
	for _, e := range entries {
		text += "      - { " + e + " }\n"
	}
	return setup(t, files{"apps/hub.md": text + "---\n"})
}

// beside is a path next to the context repo, where its code repos are.
func beside(x *Index, name string) string { return filepath.Join(filepath.Dir(x.ContextDir), name) }

func put(t *testing.T, path string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte("# skill\n"), 0o644); err != nil {
		t.Fatal(err)
	}
}

func link(t *testing.T, target, path string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
}

func hubSkills(t *testing.T, x *Index) []model.HowEntry {
	t.Helper()
	return how(t, x, "hub", "logs").Connections[0].Skills
}

// hubProblems is what `check` says about the app `hub`.
func hubProblems(t *testing.T, x *Index) []model.Problem {
	t.Helper()
	all, err := workspace.Check(x.ContextDir)
	if err != nil {
		t.Fatal(err)
	}
	var out []model.Problem
	for _, p := range all {
		if p.File == "apps/hub.md" {
			out = append(out, p)
		}
	}
	return out
}

const tail = "do: query, skill: tail, when: reading logs, repo: orders"

func TestHowReturnsARepoSkillPath(t *testing.T) {
	x := hub(t, tail)
	path := beside(x, "orders/.claude/skills/tail/SKILL.md")
	put(t, path)
	want(t, hubSkills(t, x), []model.HowEntry{{ListedOn: "app", LocatedEntry: model.LocatedEntry{Path: path,
		Entry: model.Entry{Do: "query", Skill: "tail", When: "reading logs", Repo: "orders"}}}})
	want(t, answered[*model.AppAnswer](t)(x.GetApp("hub")).App.Connections[0].Skills[0].Path, path)
	want(t, hubProblems(t, x), []model.Problem(nil))
}

func TestRepoSkillRefusesLinksAndTraversal(t *testing.T) {
	refused := func(t *testing.T, x *Index) {
		t.Helper()
		if s := hubSkills(t, x)[0]; !s.Missing || s.Path != "" {
			t.Errorf("skill = %+v, want missing", s)
		}
	}
	t.Run("linked .claude", func(t *testing.T) {
		x := hub(t, tail)
		put(t, beside(x, "outside/skills/tail/SKILL.md"))
		link(t, beside(x, "outside"), beside(x, "orders/.claude"))
		refused(t, x)
	})
	t.Run("linked SKILL.md", func(t *testing.T) {
		x := hub(t, tail)
		put(t, beside(x, "outside.md"))
		link(t, beside(x, "outside.md"), beside(x, "orders/.claude/skills/tail/SKILL.md"))
		refused(t, x)
	})
	t.Run("directory as SKILL.md", func(t *testing.T) {
		x := hub(t, tail)
		put(t, beside(x, "orders/.claude/skills/tail/SKILL.md/x"))
		refused(t, x)
	})
	t.Run("repo ../x", func(t *testing.T) {
		x := hub(t, "do: query, skill: tail, when: w, repo: ../x")
		put(t, beside(x, "x/.claude/skills/tail/SKILL.md"))
		refused(t, x)
	})
	t.Run("name ../x", func(t *testing.T) {
		dir := t.TempDir()
		put(t, filepath.Join(dir, ".claude/x/SKILL.md"))
		put(t, filepath.Join(dir, ".claude/skills/keep"))
		if path, found := repo.FindRepoSkill(dir, "../x"); found {
			t.Errorf("found %s", path)
		}
	})
}

func TestRepoSkillFallsBackToAgentsDir(t *testing.T) {
	x := hub(t, tail)
	path := beside(x, "orders/.agents/skills/tail/SKILL.md")
	put(t, path)
	want(t, hubSkills(t, x)[0].Path, path)
	first := beside(x, "orders/.claude/skills/tail/SKILL.md")
	put(t, first)
	want(t, hubSkills(t, x)[0].Path, first)
}

func TestRepoSkillAbsentRepoIsMissingButNotAProblem(t *testing.T) {
	x := hub(t, tail)
	want(t, hubSkills(t, x)[0].Missing, true)
	want(t, hubProblems(t, x), []model.Problem(nil))

	if err := os.Mkdir(beside(x, "orders"), 0o755); err != nil {
		t.Fatal(err)
	}
	want(t, hubProblems(t, x), []model.Problem{{File: "apps/hub.md",
		Message: `skill "tail" has no .claude/skills/tail/SKILL.md or .agents/skills/tail/SKILL.md in repo orders`}})

	x = hub(t, "do: query, skill: tail, when: w, repo: nowhere")
	want(t, hubProblems(t, x), []model.Problem{{Code: "unknown_repo", File: "apps/hub.md",
		Message: `skill "tail" names a repo that is not in workspace.yml`}})
}

func TestSameSkillNameInContextAndRepoBothListed(t *testing.T) {
	x := hub(t, "do: query, skill: opensearch-errors, when: context",
		"do: query, skill: opensearch-errors, when: repo, repo: orders")
	path := beside(x, "orders/.claude/skills/opensearch-errors/SKILL.md")
	put(t, path)
	skills := hubSkills(t, x)
	want(t, []string{skills[0].Path, skills[1].Path},
		[]string{filepath.Join(x.ContextDir, "skills/opensearch-errors/SKILL.md"), path})
}
