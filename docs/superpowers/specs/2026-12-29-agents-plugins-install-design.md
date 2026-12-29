# Agents, plugins and `cstl install`

## Intent

The context repo owns skills, agents and plugins. An agent gets one into its harness when it wants it or the user
asks. Later milestones build on this.

## Approaches for plugins

| Approach | Trade-off |
|---|---|
| Pointer to a published plugin | Little code; works only where the harness can install it. |
| Folder stored in the context repo | Team owns and versions the content; layouts differ by harness. |
| **Both (chosen by the owner)** | Most flexible, most work. |

## Storage

| Kind | In the context repo |
|---|---|
| skill | `skills/<name>/SKILL.md` (as now) |
| agent | `agents/<name>.md`: frontmatter `name`, `description`, optional `claude:` and `omp:` maps; body is the prompt |
| stored plugin | `plugins/<name>/` holding `.claude-plugin/plugin.json` |
| published plugin | `plugins/<name>/plugin.yml`: `source: <plugin>@<marketplace>`, optional `marketplace:` (where to add it from) |

A plugin folder has exactly one of the two forms.

## Listing and lookup

- Apps' links and connections, connectors and roles take `agents:` and `plugins:` beside `skills:`, with the same
  shape: `{ do, agent|plugin, when }`.
- `cstl how` returns `agents` and `plugins` next to `skills`, with the same ordering, de-duplication, `source`,
  `path` and `missing`.
- `cstl skills`, `cstl agents`, `cstl plugins` list everything stored, with its description.
- `cstl role attach|detach` gain `--type skill|agent|plugin` (default `skill`).
- `cstl check` reports listed items with no file and malformed agent or plugin files.

## Install

```
cstl install <skill|agent|plugin> <name> [--for claude|omp] [--dry-run] [--force]
```

`--for` defaults to `claude`. Installs are user-level.

| Kind | claude | omp |
|---|---|---|
| skill | copy folder to `~/.claude/skills/<name>/` | copy folder to `~/.omp/agent/skills/<name>/` |
| agent | write `~/.claude/agents/<name>.md` | write `~/.omp/agent/agents/<name>.md` |
| stored plugin | copy folder to `~/.claude/skills/<name>/` (loads as `<name>@skills-dir`) | refused: not supported yet |
| published plugin | run `claude plugin install <source>` (`--marketplace` when given) | run `omp plugin install <source>`; refused when `marketplace:` is given, naming the command to add it |

- An installed agent's frontmatter is `name`, `description`, plus the map for the target harness. With no `tools`
  in that map the agent inherits all tools.
- Identical target: answers `unchanged`. Different target: refused unless `--force`, which replaces only that
  item. A stored plugin and a skill of one name share a Claude folder, so the refusal covers that too.
- Links in the context repo are not followed: a linked item is treated as absent, and a link inside one is refused.
- Published plugins: arguments are passed without a shell; `source` may not be a package version and `marketplace`
  may hold no shell characters or credentials; omp installs only from a marketplace it already has; `cstl` never
  passes `-y` or `--accept-command`.
- `--dry-run` prints the files or command and changes nothing.
- The answer says what was written or run, and that a new session may be needed.

## Trust

`install` is the first thing `cstl` does beyond answering and editing the context repo, and a published plugin is
third-party code. Whoever can push to the context repo controls what is offered. The harness permission prompt on
`cstl install` is the gate, so the README says not to auto-allow it.

## Non-goals

Running agents, uninstall, update tracking, project-level installs, translating tool or model names, stored plugins
on omp.

## Left to the builder

Module layout, message wording, test fixtures.
