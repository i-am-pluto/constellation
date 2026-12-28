# Constellation Plugin Milestone 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** omp and Claude Code both answer "what calls orders?" from a markdown context repo, a SQLite index and the code graph, and today's graph is exported to files.

**Architecture:** all logic is in a Node core behind one CLI bundle (`dist/cli.js`), which also serves MCP. Claude Code uses that MCP server plus a SessionStart hook. A thin omp extension registers the same tools and runs the CLI.

**Tech Stack:** TypeScript, Node ≥ 24 (`node:sqlite`, `node:test`), `yaml`, `@modelcontextprotocol/sdk`, esbuild, codebase-memory-mcp 0.13.0.

**Spec:** `docs/plugin/design.md`, `docs/plugin/spike-results.md`. 

## Global Constraints

- New code lives in `plugin/`, except `.claude-plugin/marketplace.json` and the two ignore files. The Python app is not touched.
- Published output is compiled JavaScript in `plugin/dist/`, committed. There are **no runtime dependencies**; everything is a devDependency and bundled.
- No database server. SQLite in WAL mode, FTS5 `tokenize='trigram'`.
- codebase-memory-mcp is pinned to `0.13.0`, reached only through `src/graph/cbm.ts`. **Never run its `install`.**
- Secrets are only referenced by name (`env:NAME`). External commands get an argument list, never a shell string.
- Imports use `.ts` extensions; `tsconfig` sets `noEmit`, `strict`, `allowImportingTsExtensions`, `erasableSyntaxOnly`, `module: nodenext`.
- All commands below run from `plugin/`.

## Acceptance (added from the test design)

Besides the tests named in each task, these must hold before milestone 1 is done:

- **Silent and harmless outside a workspace** (Tasks 5, 6): from an unrelated directory, `cstl hint` and both
  adapters print and inject nothing, create no database, and exit 0. `/x/orders-old` is not inside `/x/orders`.
- **Never blocks the host** (Tasks 5, 6): corrupt `workspace.yml` or database, locked database, missing `cstl`,
  or a hung core: the hook returns within 2 s, never exits 2, and the omp handler never throws.
- **Graph failures** (Task 3): missing, wrong-version, crashing, hung or garbage-printing binary gives a clear
  error, redacted stderr, and keeps the previous links. It never reads as "no callers".
- **Export safety** (Task 4): a planted secret appears in no file, index, log or error; tombstoned items are
  absent; a second export of unchanged data is byte-identical.
- **Python app unchanged**: no file under `constellation/` or `tests/` changes.

## Review Focus

1. One hand-edited app file with bad YAML: other apps still answer, and the answer says a file was skipped (Task 2).
2. "Orders", an alias or a near miss: it resolves or suggests names. An unknown app never reads as "nothing calls it" (Task 2).
3. Graph never indexed, a repo path missing, or the binary absent: file links still answer, with a note (Tasks 2, 3).
4. Search text such as `db`, `a-b`, `"` or `OR`: results or nothing, never an SQL error (Task 2).
5. Legacy names like `../x`, two nodes with one slug, or a token in `props`: nothing written outside the output directory, nothing overwritten, secrets redacted (Task 4).

## Layout

```
plugin/
  package.json  package-lock.json  tsconfig.json  build.mjs  README.md
  .claude-plugin/plugin.json
  hooks/hooks.json
  src/cli.ts  src/mcp.ts
  src/core/{paths,schema,files,db,query,tool-specs,tools}.ts
  src/graph/cbm.ts
  src/legacy/{dump,export}.ts
  src/omp/extension.ts
  dist/cli.js  dist/omp.js
  test/*.test.ts  test/fixtures/{ctx,shop,cbm,legacy}/
.claude-plugin/marketplace.json
```

Context repo layout: `workspace.yml`, `apps/<slug>.md`, `decisions/*.md`, `tasks/*.md`, and `unmapped.yml` (export only).

---

### Task 1: Scaffold, file format, `init` and `check`

**Files:**
- Create: `plugin/{package.json,tsconfig.json,build.mjs}`, `src/core/{paths,schema,files}.ts`, `src/cli.ts`, `test/files.test.ts`, `test/fixtures/ctx/{workspace.yml,apps/{orders,payments,web-checkout}.md}`
- Modify: `.gitignore` (add `node_modules/`), `.dockerignore` (add `plugin/`)

**Interfaces (Produces):**

```ts
// schema.ts
type By = 'person'|'scanner'|'agent'; type Status = 'current'|'stale'|'disputed';
interface Evidence { repo: string; path: string; line?: number; hash?: string }
interface Origin { by: By; status: Status; evidence: Evidence[]; confidence?: number }
interface EdgeSkill { do: string; skill: string; when: string }
interface Link extends Origin { to: string; type: string; via?: string; skills: EdgeSkill[] }
interface Connection extends Origin { role: string; use: string; kind?: 'mcp'|'cli'|'http'|'files';
  info?: string|Record<string, unknown>; auth?: string; read: string[]; skills: EdgeSkill[]; on?: string }
interface Fact extends Origin { fact: string }
interface App { name: string; aliases: string[]; repo?: string; path?: string; description?: string; owners: string[];
  docs: { title: string; url?: string; path?: string }[]; deployments: ({ name: string } & Record<string, unknown>)[];
  links: Link[]; connections: Connection[]; facts: Fact[]; body: string }
interface Workspace { team?: string; repos: Record<string, { path?: string; url?: string }>;
  connectors: Record<string, Record<string, unknown>>; parties: Record<string, Record<string, unknown>> }
interface Problem { file: string; message: string }
function parseApp(file: string, text: string): App            // throws Error("<field path>: <reason>")
function parseWorkspace(text: string): Workspace
function renderApp(app: App): string                          // parseApp(renderApp(a)) deep-equals a
// files.ts
function loadContext(dir: string): { workspace: Workspace; apps: (App & { file: string })[];
  notes: { kind: 'decision'|'task'; file: string; title: string; body: string }[]; problems: Problem[] }
// paths.ts
function resolveContextDir(opts: { flag?: string; cwd: string; env: NodeJS.ProcessEnv }): string | null
function dbPath(contextDir: string, env: NodeJS.ProcessEnv): string
```

**Format rules:**
- `name` must equal the file stem and match `^[a-z0-9][a-z0-9._-]*$`. `links[].to` is required; connections need `role` and `use`.
- Defaults: `by: person`, `status: current`, link `type: calls`, arrays empty.
- A link lives in the **source** app's file: `orders.md` with `to: payments` means orders → payments.
- `type` is open text. `auth` must match `^env:[A-Z0-9_]+$`. Unknown keys are ignored.
- `path` is the app's subdirectory in a monorepo. Repo paths may start with `~` or be relative to the context directory.
- Context resolution order: `--context` flag, `CSTL_CONTEXT`, nearest ancestor of cwd holding `workspace.yml`, then `context` in `${XDG_CONFIG_HOME:-~/.config}/cstl/config.json`.
- DB path: `CSTL_DB`, else `${XDG_DATA_HOME:-~/.local/share}/cstl/<first 12 hex of sha256(realpath(contextDir))>.db`.

- [ ] **Step 1:** `package.json`: `name: "constellation"`, `type: "module"`, `engines.node: ">=24"`, `bin.cstl: "dist/cli.js"`, `omp.extensions: ["./dist/omp.js"]` (the file arrives in Task 6), scripts `build`, `test` (`node --test "test/**/*.test.ts"`), `typecheck` (`tsc --noEmit`). Run `npm install -D typescript @types/node esbuild yaml @modelcontextprotocol/sdk` and commit the lockfile.
- [ ] **Step 2:** write the failing tests in `test/files.test.ts`:
  - `parses defaults`: a link written as `- to: payments` gives `{to:'payments', type:'calls', by:'person', status:'current', evidence:[], skills:[]}`.
  - `round trip`: `parseApp(renderApp(parseApp(orders)))` deep-equals the first parse, including edge skills and evidence.
  - `rejects literal secret`: `auth: sk-abc` throws a message containing `connections[0].auth`.
  - `name must match file`: throws.
  - `one bad file is a problem`: `loadContext` with a broken YAML file returns the other three apps and one `Problem` naming it.
  - `context resolution order`: flag beats env, env beats ancestor, ancestor beats config.
- [ ] **Step 3:** `node --test test/files.test.ts` fails (module not found).
- [ ] **Step 4:** implement. In the fixture, `web-checkout.md` links to `orders` (`via: "HTTP POST /orders"`) and `orders.md` links to `payments`.
- [ ] **Step 5:** add the CLI (`node:util` `parseArgs`):
  - `cstl init <dir> [--force]` creates `workspace.yml`, `apps/`, `decisions/`, `tasks/` and writes the config pointer. It refuses to replace a different pointer without `--force`.
  - `cstl check` prints problems and exits 1 if there are any.
- [ ] **Step 6:** `build.mjs` runs esbuild on `src/cli.ts` to `dist/cli.js`: `platform: node`, `format: esm`, `target: node24`, shebang plus `createRequire` banner.
- [ ] **Step 7:** `node --test test/files.test.ts && npm run typecheck && npm run build` passes. Commit `feat(plugin): context file format`.

### Task 2: SQLite index and queries

**Files:** Create `src/core/{db,query}.ts`, `test/query.test.ts`; modify `src/cli.ts`.

**Interfaces:**
- Consumes: `loadContext`, `dbPath`.
- Produces:

```ts
interface Core { db: DatabaseSync; contextDir: string }
interface GraphLink { src: string; dst: string; type: string; via: string; evidence: Evidence[] }
interface LinkRow extends Origin { from: string; to: string; type: string; via?: string; origin: 'file'|'graph'; skills: EdgeSkill[] }
function openCore(contextDir: string, env?: NodeJS.ProcessEnv): Core
function reindex(core: Core): { apps: number; links: number; problems: number }
function ensureFresh(core: Core): void
function saveGraphLinks(core: Core, links: GraphLink[], indexedAt: string): void   // replaces all
function listApps(core: Core): { apps: { name: string; description?: string; owners: string[] }[]; notes: string[] }
function getApp(core: Core, name: string): { found: true; app: App; notes: string[] } | NotFound
function appLinks(core: Core, name: string, direction: 'in'|'out'|'both'): { found: true; app: string; links: LinkRow[]; notes: string[] } | NotFound
function search(core: Core, query: string): { hits: { kind: 'app'|'decision'|'task'; ref: string; title: string; snippet: string }[] }
type NotFound = { found: false; asked: string; suggestions: string[]; notes: string[] }
```

**Tables** (`db.ts`; `journal_mode=WAL`, `busy_timeout=5000`):

| Table | Columns |
| --- | --- |
| `meta` | `key` PK, `value` (schema_version, fingerprint, graph_indexed_at) |
| `apps` | `slug` PK, `repo`, `file`, `data` JSON |
| `aliases` | `alias`, `slug`, PK both |
| `links` | `src`, `dst`, `type`, `via`, `data` JSON |
| `graph_links` | `src`, `dst`, `type`, `via`, `evidence` JSON |
| `connections` | `app`, `role`, `use`, `kind`, `data` JSON |
| `problems` | `file`, `message` |
| `docs_fts` | fts5(`ref` UNINDEXED, `kind` UNINDEXED, `title`, `body`, tokenize='trigram') |

**Decisions:**
- The fingerprint is a sha256 of the sorted `relpath:mtimeMs:size` of `workspace.yml` and all indexed markdown.
- `reindex` runs in one `BEGIN IMMEDIATE` transaction and never touches `graph_links`.
- A `schema_version` mismatch drops and recreates every table.
- Name resolution is case-insensitive over slug then alias. Suggestions are up to 5 slugs that share a substring or token.
- `appLinks` merges both sources. A graph row with the same `(from, to, type)` as a file row is dropped, and the file row gains the graph row's evidence.
- Search quotes each token (doubling inner quotes). If any token is shorter than 3 characters, use `LIKE` with escaping.
- Notes are exactly `"N files have errors; run cstl check"` and `"code graph never indexed; run cstl graph index"`.

- [ ] **Step 1:** write failing tests:
  - `who calls orders`: `appLinks(core,'orders','in').links` has one row, `from:'web-checkout'`, `origin:'file'`.
  - `case and alias`: `'Orders'` and the fixture alias `'order-service'` resolve to `orders`.
  - `unknown is not empty`: `'ordres'` gives `found:false` with `suggestions` including `'orders'`.
  - `edit is picked up`: add a link to a file, call `ensureFresh`, the row appears.
  - `bad file`: other apps still answer and `notes` includes `1 files have errors; run cstl check`.
  - `graph never indexed` appears in `notes`; after `saveGraphLinks` it does not.
  - `graph and file link merge` into one row with evidence; `graph_links` survives `reindex`.
  - `hostile search`: `db`, `a-b`, `"`, `OR`, `%` do not throw; `search('pay')` hits `payments`.
- [ ] **Step 2:** `node --test test/query.test.ts` fails.
- [ ] **Step 3:** implement, then add `cstl reindex`, `apps`, `app <name>`, `links <name> [--direction in|out|both]` (default both), `search <query>`. All accept `--context`, print JSON and call `ensureFresh` first.
- [ ] **Step 4:** `node --test test/query.test.ts && npm run typecheck` passes. Commit `feat(plugin): SQLite index and queries`.

### Task 3: Graph wrapper

**Files:** Create `src/graph/cbm.ts`, `test/cbm.test.ts`, `test/fixtures/shop/{orders/app.py,web-checkout/app.py,ctx/…}`, `test/fixtures/cbm/*`; modify `src/cli.ts`.

**Interfaces:**
- Consumes: `Workspace`, `App`, `saveGraphLinks`, `GraphLink`.
- Produces:

```ts
type Exec = (args: string[]) => Promise<string>               // stdout of one cbm run
function cbmExec(env: NodeJS.ProcessEnv): Promise<Exec>      // CSTL_CBM_BIN, else codebase-memory-mcp on PATH
function projectName(contextDir: string, repoKey: string): string   // `cstl-<hash8>-<repoKey>`
function parseCrossLinks(stdout: string): RawLink[]
interface RawLink { relation: string; fromProject: string; fromPath: string; fromLine?: number; toProject: string; route: string }
function toAppLinks(raw: RawLink[], contextDir: string, apps: App[]): GraphLink[]
function indexGraph(core: Core, exec: Exec, only?: string[]): Promise<{ indexed: string[]; failed: { repo: string; error: string }[]; links: number }>
```

**Decisions:**
- Per repo: `cli index_repository --repo-path <p> --name <projectName> --mode fast`. Then the cross-repo pass (`--mode cross-repo-intelligence --target-projects '*'`), then `cli query_graph --project <p> --query <cypher>`.
- Discard results whose project is not one of this context's.
- Map a project and file path to an app by the longest `app.path` prefix within that repo, else the repo's only app, else the repo key. Skip self-links.
- An HTTP relation gets `type: calls`; other relations get the lowercased suffix. Deduplicate on `(src,dst,type,via)`.
- A failed repo is reported and the others continue. If any repo fails, do not replace `graph_links`; keep the previous set.
- `exec` uses `execFile` with a 64 MB buffer and a 10 minute timeout.
- A wrong version raises an error naming the found and expected versions. A missing binary raises an error naming `CSTL_CBM_BIN`.

- [ ] **Step 1: record real output.** Obtain the 0.13.0 binary and point `CSTL_CBM_BIN` at it (do not run `install`). Create the fixture: `orders` serves `POST /orders`; `web-checkout` calls `http://orders:8000/orders` as a literal. Run the three commands. Save the raw stdout of each, and of `--version`, under `test/fixtures/cbm/`. Write the working Cypher as a constant `CROSS_QUERY` in `cbm.ts`; it must return every `RawLink` field. **If cross-repo relations cannot be queried with all those fields, stop and report it. Do not invent a matcher.**
- [ ] **Step 2:** write failing tests with a fake `Exec` that replays the recordings:
  - `parses recorded cross link`: exactly one `RawLink` from web-checkout to orders, with the recorded path and line.
  - `monorepo mapping`: longest `path` prefix wins.
  - `one repo fails`: it appears in `failed`, the other is indexed, the earlier `graph_links` remain.
  - `missing path` lands in `failed` with `no path for repo`.
  - `never calls install`: no recorded argument list contains `install`.
- [ ] **Step 3:** `node --test test/cbm.test.ts` fails, then implement. Add `cstl graph index [repo…]` and `cstl graph status` (binary version, `graph_indexed_at`, link count).
- [ ] **Step 4:** the test passes. `cstl graph index --context test/fixtures/shop/ctx && cstl links orders --direction in --context test/fixtures/shop/ctx` shows `web-checkout` with `origin: "graph"` (here `cstl` means `node dist/cli.js` after `npm run build`). Commit `feat(plugin): code graph wrapper`.

### Task 4: Export today's graph

**Files:** Create `src/legacy/{dump,export}.ts`, `test/export.test.ts`, `test/fixtures/legacy/dump.json`; modify `src/cli.ts`.

**Interfaces:**
- Consumes: `renderApp`, `App`, `Workspace`.
- Produces:

```ts
interface Dump { nodes: {id,type,name,props,confidence,source,tombstoned}[];
  edges: {id,type,src,dst,props,connection_info,confidence,source,tombstoned}[]; edge_types: {name,category}[] }
function readDump(container: string): Promise<Dump>
function exportDump(dump: Dump): { files: Map<string,string>; counts: { written: number; unmapped: number; tombstoned: number; redacted: number } }
function writeExport(outDir: string, files: Map<string,string>, force: boolean): void
```

`readDump` runs `execFile('docker', ['exec', container, 'psql', '-U','constellation','-d','constellation','-At','-c', SQL])`, where `SQL` builds one JSON object with `json_agg` over the three tables.

**Mapping:**

| Legacy | Output |
| --- | --- |
| application node | `apps/<slug>.md`; `props.aliases` to `aliases` |
| repository + `contains` | `workspace.repos[slug] = {path, url: remote_url}`; the app's `repo` |
| `deployed_as` | the app's `deployments` |
| party + `owned_by` | `workspace.parties`; `owners` |
| document via `documented_in` or `contains` | the app's `docs` |
| connector node | `workspace.connectors[slug]` (name, props) |
| application → connector edge | `connections`: `role` = edge category (else edge type), `use` = slug, `info` = `connection_info` (else edge props), no `kind` |
| repository or deployment → connector edge | the same on each related app, with `on: repository` or `on: deployment:<name>` |
| `depends_on` app→app | link `type: depends_on` |
| `called_by` A→B | link in **B** to A, `type: calls` |
| `sends_to` + `receives_from` through an interface | link from each sender to each receiver, `type: sends`, `via` = interface name |
| task node | `tasks/<slug>.md` (frontmatter `id`, `title`, `apps`, `props`) |
| anything else | `unmapped.yml`, the full record |

**Decisions:**
- `source` `user:` → `by: person`, `scanner:` → `scanner`, `model:` → `agent`. Keep `confidence`. Never invent evidence.
- Unused node `props` go into the app body as a fenced YAML block.
- Slugs: lowercase, runs outside `[a-z0-9._-]` become `-`, leading dots and dashes stripped, empty becomes `item`. Collisions get `-2`, `-3` in node-id order.
- Redact values under keys matching `/token|secret|password|api[_-]?key/i` unless they start with `env:`, and URL credentials, to `[redacted]`. This covers props and `connection_info` text.
- Every live node and edge is either written or in `unmapped.yml`; tombstoned ones are only counted.
- `writeExport` refuses if `apps/` already holds any `.md` and `--force` is absent.

- [ ] **Step 1:** write failing tests on a synthetic dump with one of each row above:
  - `every record accounted`: each live id is in the output or `unmapped.yml`.
  - `called_by reverses`.
  - `interface joins sender to receiver`.
  - `hostile name` `../x`: every key of `files` stays relative, without `..` segments.
  - `slug collision`: two files.
  - `secret redacted`: a `ghp_…` value under `props.token` appears nowhere; `redacted >= 1`.
  - `output loads clean`: after writing, `loadContext(out).problems` is empty.
  - `refuses overwrite`.
- [ ] **Step 2:** `node --test test/export.test.ts` fails, then implement. Add `cstl export-legacy --out <dir> [--container constellation-db-1] [--input dump.json] [--force]`, printing the counts.
- [ ] **Step 3:** the test passes. Commit `feat(plugin): export legacy graph`.
- [ ] **Step 4:** run the real export into a new directory outside this repo. Check that `written + unmapped + tombstoned` equals the row totals, that `cstl check` is clean, and report `unmapped.yml` by type. Do not commit the output here.

### Task 5: Tools, MCP server, Claude Code adapter

**Files:** Create `src/core/{tool-specs,tools}.ts`, `src/mcp.ts`, `.claude-plugin/plugin.json`, `hooks/hooks.json`, `../.claude-plugin/marketplace.json`, `test/mcp.test.ts`, `dist/cli.js`; modify `src/cli.ts`.

**Interfaces:**
- Consumes: the query functions.
- Produces:

```ts
// tool-specs.ts: pure data, no node: imports
interface ToolSpec { name: string; description: string; params: Record<string, { description: string; required?: boolean }> }  // all strings
const TOOLS: ToolSpec[]
// tools.ts
function runTool(name: string, args: Record<string,string>, opts: { cwd: string; env: NodeJS.ProcessEnv }): unknown
function sessionHint(opts: { cwd: string; env: NodeJS.ProcessEnv }): string   // '' when nothing to say
```

| Tool | Params | Description |
| --- | --- | --- |
| `list_apps` | none | List the team's apps with owners. |
| `get_app` | `app` | Owners, docs, links, connections and facts of one app. |
| `app_links` | `app`, `direction?` (`in`/`out`/`both`) | What calls an app (`in`) and what it calls or depends on (`out`), with evidence. Use for "what calls X?". |
| `search_context` | `query` | Search apps, decisions and tasks. |

**Decisions:**
- With no context configured, `runTool` returns `{ error: "No context repo. Run: cstl init <dir>" }`. A bad `direction` is an error naming the three values.
- The hint is given **only** when cwd is inside the context directory or a known repo path (compared by whole path segments, after `realpath`); otherwise it is empty. The tools themselves work from anywhere.
- The hint is `Constellation knows N apps (up to 20 names). For who-calls-what, owners and logs use its tools.` If cwd is inside a known repo path, it also says `This directory is <app>.`
- `mcp.ts` uses the SDK's low-level `Server` over stdio with raw JSON Schema, and calls `ensureFresh` on each call. Nothing but protocol goes to stdout.
- CLI: `cstl mcp`, `cstl tool <name> --args <json> [--cwd <dir>]`, `cstl hint` (always exits 0, prints nothing on any error).
- `plugin.json`: `mcpServers.cstl = {command:"node", args:["${CLAUDE_PLUGIN_ROOT}/dist/cli.js","mcp"]}`. **No `.mcp.json` file**, because omp would pick it up.
- `hooks.json`: `SessionStart` runs `node "${CLAUDE_PLUGIN_ROOT}/dist/cli.js" hint`.
- Marketplace: name `constellation`, one plugin, `source: "./plugin"`.

- [ ] **Step 1:** write failing tests in `test/mcp.test.ts`, spawning `dist/cli.js mcp` with `CSTL_CONTEXT`:
  - `lists four tools`.
  - `app_links in orders` returns text containing `web-checkout`.
  - `no context` returns the `cstl init` message and the server stays alive.
  - `hint silent without context`: exit 0, empty stdout.
  - `hint silent outside known repos`: a configured context and an unrelated cwd give empty stdout.
  - `dist matches source`: build into a temporary directory and compare bytes with `dist/`.
  - `bundle is self-contained`: copy only `dist/cli.js` to a temporary directory and `tool list_apps` still works.
- [ ] **Step 2:** `node --test test/mcp.test.ts` fails, then implement and run `npm run build`. The test passes.
- [ ] **Step 3:** verify in Claude Code: `CSTL_CONTEXT=$PWD/test/fixtures/ctx claude --plugin-dir . -p "what calls orders? use constellation" --allowedTools mcp__plugin_constellation_cstl__app_links`. The answer must name `web-checkout`. If the tool name or variable substitution differs, read the real one with `claude --plugin-dir . mcp list` and correct the manifest and README.
- [ ] **Step 4:** verify a marketplace install with a throwaway `CLAUDE_CONFIG_DIR`: `claude plugin marketplace add <repo root>`, then `claude plugin install constellation@constellation`. Confirm the cached copy contains `dist/cli.js` and `mcp list` shows the server connected. If login blocks the model turn, the listing is enough.
- [ ] **Step 5:** commit `feat(plugin): MCP tools and Claude Code adapter`.

### Task 6: omp adapter

**Files:** Create `src/omp/extension.ts`, `test/omp.test.ts`, `dist/omp.js`; modify `build.mjs` (second entry).

**Interfaces:** Consumes `TOOLS`, `cstl tool`, `cstl hint`. Produces the default export `(pi: ExtensionAPI) => void`, with the types imported as `import type` only.

**Decisions:**
- One `pi.registerTool` per spec: `pi.zod.object` of strings, `approval: "read"`, `loadMode: "essential"`.
- `execute` runs `pi.exec('node', [cliPath, 'tool', name, '--args', JSON.stringify(params), '--cwd', ctx.cwd], { cwd: ctx.cwd, signal })` and returns stdout as text. A non-zero exit throws with stderr.
- `cliPath = fileURLToPath(new URL('./cli.js', import.meta.url))`.
- `before_agent_start` returns the hint once per factory instance as `{message:{customType:'constellation-hint', content, display:false, attribution:'agent'}}`. It returns nothing for `reason === 'revive'`, an empty hint or an exec failure.
- Nothing runs `exec` at load, because omp validates the factory at install.

- [ ] **Step 1:** check the `ExecResult` field names (`stdout`, `stderr`, `code`) in the installed omp types or with a one-off `pi.logger` probe.
- [ ] **Step 2:** write failing tests against `dist/omp.js` with a fake `pi` whose `exec` really spawns:
  - `tool answers`: `app_links` with `{app:'orders',direction:'in'}` contains `web-checkout`.
  - `hint injected once`: the first call returns a message, the second nothing.
  - `missing node does not throw from before_agent_start`.
- [ ] **Step 3:** implement and build; `node --test test/omp.test.ts test/mcp.test.ts` passes.
- [ ] **Step 4:** run `omp plugin link "$PWD"`, then `CSTL_CONTEXT=$PWD/test/fixtures/ctx omp -p "what calls orders? use constellation"`. The answer must name `web-checkout`. Confirm in the session transcript that `app_links` ran and no `mcp__…cstl` duplicate exists.
- [ ] **Step 5:** commit `feat(plugin): omp adapter`.

### Task 7: Acceptance through the graph, and install docs

**Files:** Create `plugin/README.md`; adjust `test/fixtures/shop/ctx`.

- [ ] **Step 1:** make sure `shop/ctx` app files contain **no links**, so the answer can only come from the graph.
- [ ] **Step 2:** run `cstl graph index --context test/fixtures/shop/ctx`, then the prompts from Task 5 Step 3 and Task 6 Step 4 with that context. Both must name `web-checkout` and cite its `app.py` line.
- [ ] **Step 3:** write the README:
  - Requirements: Node 24 on PATH, and the 0.13.0 binary via `CSTL_CBM_BIN`.
  - Install in Claude Code (marketplace or `--plugin-dir`) and omp (`omp plugin link`).
  - `npm link` for the `cstl` command, and `cstl init`.
  - The frontmatter schema, using the fixture `orders.md` as the example.
  - Rebuild `dist/` before committing.
- [ ] **Step 4:** `npm test && npm run typecheck` (this package only). Commit `docs(plugin): install and file format`.

---

## Spec coverage

All six milestone 1 items are covered: core (1, 2, 5), file format (1), SQLite index (2), graph wrapper (3), both adapters (5, 6), export (4).

Design items that touch these areas but are **not** covered, by design:
- `/setup`, the pinned binary download and onboarding that writes facts (milestone 2). The binary is supplied by hand in milestone 1.
- Link resolvers for env vars, topics, spawned commands, shared databases and libraries (milestone 2). The graph only finds what the tool finds.
- `load_edge` and default edge skills (milestone 2). The schema stores skills and `get_app` returns their names.
- Evidence hashing and staleness, capture and distill, the full brief (milestone 3).
- Connector execution (milestone 4). Run, cost and queue tables (milestones 3, 5, 6).
- Exporting `vendors`, loops, questions, proposals, chats and `code_facts`; only the graph is exported.

## Risks and compatibility

1. **Graph output is the main unknown.** If cross-repo relations cannot be queried with caller path and target project, Task 3 stops. Acceptance would then rest on file links until the milestone 2 resolvers exist.
2. **Few real links.** The spike found none on eight real repositories, so "what calls X?" on your own apps will mostly rely on exported or hand-written links. The acceptance proof is a fixture.
3. **The graph tool's store is global per user.** `--target-projects '*'` also scans unrelated projects; results are filtered by the `cstl-<hash>` prefix.
4. **Committed `dist/`** can drift or conflict on merge. The byte-comparison test catches drift.
5. **omp duplicates:** if omp is also set to read Claude Code's plugin registry, it may see the MCP tools and the extension tools together.
6. **Shared repo paths are per machine.** `workspace.yml` paths from the export are absolute to this machine; a per-machine override is needed before a second person uses it.
7. **Exported content may be sensitive.** Redaction is pattern-based, so read the export before committing or sharing it.
8. **`node:sqlite`** may print an experimental warning on stderr in Node 24. This does not affect the MCP protocol.

