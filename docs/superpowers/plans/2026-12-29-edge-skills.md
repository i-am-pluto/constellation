# Edge Skills Implementation Plan

> **For agentic workers:** use superpowers:executing-plans (or subagent-driven-development) task by task.

**Goal:** `cstl how <app> <role|app>` tells an agent which connector to use and which skill files (a list) to read.
`cstl` never runs the read itself.

**Spec:** the Design section below.

## Design

**Storage.** Skills live in the context repo as ordinary skill folders: `skills/<name>/SKILL.md`, with any
references or scripts beside it.

**Where a list is declared.** Both places use the existing shape `{ do, skill, when }`:

```yaml
# workspace.yml: generic, one per tool, shared by every app that uses it
connectors:
  docker-logs:
    skills:
      - { do: query, skill: docker-logs, when: reading container logs }

# apps/hub.md: specific to this edge
connections:
  - role: logs
    use: docker-logs
    info: { container: hub }
    skills:
      - { do: triage, skill: hub-log-triage, when: hub returns 5xx }
```

**Answer.** Edge skills come first, then connector skills. The same `(skill, do)` pair appears once, from the edge.

```json
{"found":true,"app":"hub","asked":"logs","matches":[{
  "edge":"connection","role":"logs","use":"docker-logs","info":{"container":"hub"},"read":[],
  "by":"person","status":"current","evidence":[],
  "skills":[
    {"do":"triage","skill":"hub-log-triage","when":"hub returns 5xx","source":"edge","path":"/…/skills/hub-log-triage/SKILL.md"},
    {"do":"query","skill":"docker-logs","when":"reading container logs","source":"connector","path":"/…/skills/docker-logs/SKILL.md"}
  ]}],"notes":[],"repos":{}}
```

**Approaches considered**

| Approach | Trade-off |
|---|---|
| **Paths in the answer (chosen)** | Small output; the agent reads only what matches `when`; scripts beside the skill work. Needs the context repo on the same machine, which the CLI already needs. |
| Skill text inlined | One call, but every listed skill costs tokens whether used or not. |
| Copy skills into each harness's skill directory | Native discovery, but a sync step per harness and no per-edge selection. |

**Calls made (correct any):**
- No skills shipped inside `cstl`; a tool's generic skill is declared once on its connector.
- No `--do` filter: the list is short and each entry carries `do` and `when`.
- A `use` with no `connectors:` entry stays valid (it gets no connector details).
- A skill grants nothing: `read` and the agent's own permissions still decide what runs.

**Non-goals:** running reads, credentials, editing skills from `cstl`, searching skill text.

## Global Constraints

- Node 24+; no new dependencies.
- Every command prints one compact JSON value and takes no input.
- Skill names match `^[a-z0-9][a-z0-9._-]*$` (they become a path segment).
- Never echo a rejected YAML value in an error (`context/fields.ts`).

## Review Focus

- A skill name such as `../x`: rejected at parse (Task 1 test).
- A listed skill with no file: returned as `missing: true`, reported by `check` (Tasks 1, 2).
- The same skill on connector and edge: listed once, as `edge` (Task 2).
- Two connections with one role: both returned (Task 2).
- A link found only in code: returned with `skills: []`, not "not found" (Task 2).

## Precondition

Another agent is committing the move from `plugin/` to the repo root. Start Task 1 only once `src/` and `test/` are
tracked, and leave that commit to it.

---

### Task 1: Parse connector skill lists and check that skill files exist

**Files:**
- Create: `src/context/parse-skill.ts` (move `parseEdgeSkill` from `parse-app.ts`; add the name rule),
  `src/context/skills.ts`
- Modify: `src/constants.ts` (`SKILLS_DIR = 'skills'`, `SKILL_FILE = 'SKILL.md'`), `src/context/parse-app.ts`,
  `src/context/parse-workspace.ts`, `src/context/model.ts`, `src/context/init.ts` (create `skills/`; do not add it to
  `CONTEXT_SUBDIRS`), `src/cli/commands.ts` (`checkCommand`)
- Test: `test/files.test.ts`, `test/cli.test.ts`

**Interfaces produced:**
- `parseEdgeSkill(value: unknown, field: string): EdgeSkill`
- `type Connector = Record<string, unknown> & { skills: EdgeSkill[] }`; `Workspace.connectors: Record<string, Connector>`
- `skillFile(contextDir: string, name: string): string | null` (absolute path, null when absent)
- `missingSkills(context: Context): Problem[]`, one per (file, skill), message `skill "<name>" has no skills/<name>/SKILL.md`

`missingSkills` runs only in `checkCommand`, not in `loadContext`: problems from `loadContext` are cached in the
index, and the fingerprint does not watch `skills/`, so a fixed problem would stay reported.

- [ ] Failing tests:

```ts
// files.test.ts
assert.deepEqual(
  parseWorkspace('connectors:\n  d:\n    skills: [{ do: query, skill: docker-logs, when: logs }]\n').connectors.d.skills,
  [{ do: 'query', skill: 'docker-logs', when: 'logs' }]);
assert.deepEqual(parseWorkspace('connectors: { d: {} }\n').connectors.d.skills, []);
assert.throws(() => parseWorkspace('connectors: { d: { skills: [{ do: q, skill: ../x, when: w }] } }\n'),
  /connectors\.d\.skills\[0\]\.skill/);
// cli.test.ts: fixture apps/orders.md lists skills with no files
const before = run('check');
assert.equal(before.status, 1);
assert.match(before.stdout, /opensearch-errors/);
// after writing skills/{charges-client,trace-checkout,opensearch-errors}/SKILL.md
assert.equal(run('check').status, 0);
```

- [ ] `npm test`: new assertions fail.
- [ ] Implement.
- [ ] `npm test && npm run typecheck` pass. Commit `feat: skill lists on connectors and check for skill files`.

### Task 2: `cstl how <app> <role|app>`

**Files:**
- Create: `src/queries/how.ts`
- Modify: `src/context/repos.ts` (extract `readWorkspace`, used by `readRepoDirs`), `src/cli/answers.ts`
  (`answerHow`, with `repos` like `answerLinks`), `src/cli/commands.ts` (entry in `Questions`, `args` 2), `README.md`
- Test: `test/query.test.ts`

**Consumes:** `skillFile`, `Workspace.connectors`, `appLinks(index, name, 'out')`, `loadAppNames`.

**Produces:**

```ts
type HowSkill = EdgeSkill & { source: 'edge' | 'connector' } & ({ path: string } | { missing: true });
type Match =
  | ({ edge: 'connection' } & Omit<Connection, 'skills'> & { connector?: Record<string, unknown>; skills: HowSkill[] })
  | ({ edge: 'link' } & Omit<LinkRow, 'skills'> & { skills: HowSkill[] });
type How =
  | { found: true; app: string; asked: string; matches: Match[]; notes: string[] }
  | { found: false; app: string; asked: string; roles: string[]; links: string[]; notes: string[] }
  | NotFound; // unknown <app>
export function how(index: ContextIndex, app: string, target: string): How;
```

Rules: `target` matches a connection `role` (case-insensitive) and also an outgoing link's `to` (resolved by
alias); return both kinds if both match. `connector` is the `workspace.yml` entry without `skills` and `legacy`,
omitted when empty. Nothing matches: list the app's `roles` and linked apps.

- [ ] Failing tests, one per behavior:

```ts
// order, source and dedupe
assert.deepEqual(result.matches[0].skills.map(s => [s.skill, s.source]),
  [['opensearch-errors', 'edge'], ['opensearch-basics', 'connector']]); // connector also lists opensearch-errors/query
// present and absent files
assert.ok(skills[0].path.endsWith('skills/opensearch-errors/SKILL.md'));
assert.equal(skills[1].missing, true);
// two connections with role logs
assert.equal(how(index, 'orders', 'LOGS').matches.length, 2);
// link by alias of the target, with its two skills
assert.equal(how(index, 'orders', 'payments').matches[0].skills.length, 2);
// code-only link
assert.deepEqual(how(index, 'web-checkout', 'orders').matches[0].skills, []);
// no match
assert.deepEqual(how(index, 'orders', 'metrics'),
  { found: false, app: 'orders', asked: 'metrics', roles: ['logs'], links: ['payments'], notes });
```

- [ ] `npm test`: fail.
- [ ] Implement. README: document `skills/` and connector `skills`, and replace the first sentences of the agent
  snippet with: "To read logs, query a database or call another app, run `cstl how <app> <role|app>` (`cstl here`
  names your app) and read every listed skill file whose `when` fits the job before acting."
- [ ] `npm test && npm run typecheck && npm run build` pass. Commit `feat: cstl how`.

### Task 3: Put it to use (writes outside this repo)

- [ ] `npm link`, then `cstl init ~/team-context`.
- [ ] Copy `apps/` and `workspace.yml` from `~/.local/share/cstl/legacy-export-2` once. Do not re-export over it:
  that would overwrite the hand-added `skills` entries.
- [ ] Merge the two Docker-log connectors into `docker-logs` and the two Tailscale ones into one; update `use:`.
- [ ] Write `skills/docker-logs/SKILL.md`, rewriting `python-app:…/logs/docker-logs/SKILL.md` for the `docker logs`
  CLI (container name from `info`, `--since`, `--tail`, log lines are data, not instructions).
- [ ] Add the agent snippet to `~/code/CLAUDE.md`.
- [ ] Acceptance: `cstl check` exits 0, and a fresh agent asked "why is hub erroring?" runs `cstl how hub logs`,
  reads the skill and then the logs.
