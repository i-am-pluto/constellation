import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { getMeta } from './core/db.ts';
import { loadContext } from './core/files.ts';
import { configPath, resolveContextDir } from './core/paths.ts';
import { appLinks, ensureFresh, getApp, listApps, openCore, reindex, search, type Core } from './core/query.ts';
import { runTool, sessionHint } from './core/tools.ts';
import { CBM_VERSION, cbmExec, indexGraph } from './graph/cbm.ts';
import { parseDump, readDump } from './legacy/dump.ts';
import { exportDump, writeExport } from './legacy/export.ts';
import { serveMcp } from './mcp.ts';

const USAGE = `usage: cstl <command> [--context <dir>]
  init <dir> [--force]   create a context repo and point this user at it
  check                  report files that cannot be read
  reindex                rebuild the search index
  apps                   list apps
  app <name>             one app
  links <name> [--direction in|out|both]
  search <query>         search apps, decisions and tasks
  graph index [repo...]  index the code and store who calls whom
  graph status           code graph binary, last index and link count
  export-legacy --out <dir> [--container constellation-db-1] [--input dump.json] [--force]
                         write the previous app's graph as context files
  mcp                    serve the tools over stdio (MCP)
  tool <name> [--args <json>] [--cwd <dir>]
                         run one tool
  hint                   what a new session is told; never fails`;

function init(target: string, force: boolean): void {
  const dir = resolve(target);
  const file = configPath(process.env);
  let config: Record<string, unknown> = {};
  try {
    config = JSON.parse(readFileSync(file, 'utf8'));
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code !== 'ENOENT' && !force) {
      throw new Error(`cannot read ${file}; fix it or pass --force`);
    }
  }
  const current = config?.context;
  if (current && resolve(dirname(file), String(current)) !== dir && !force) {
    throw new Error(`${file} already points at ${current}; pass --force to replace it`);
  }
  for (const sub of ['apps', 'decisions', 'tasks']) mkdirSync(join(dir, sub), { recursive: true });
  try {
    writeFileSync(join(dir, 'workspace.yml'), 'repos: {}\n', { flag: 'wx' });
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code !== 'EEXIST') throw e;
  }
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, `${JSON.stringify({ ...config, context: dir }, null, 2)}\n`);
  console.log(`context repo: ${dir}`);
}

function contextDir(flag: string | undefined): string {
  const dir = resolveContextDir({ flag, cwd: process.cwd(), env: process.env });
  if (!dir) throw new Error('No context repo. Run: cstl init <dir>');
  return dir;
}

function check(dir: string): void {
  const { problems } = loadContext(dir);
  for (const p of problems) console.log(`${p.file}: ${p.message}`);
  if (problems.length) process.exitCode = 1;
}

function freshCore(flag: string | undefined): Core {
  const dir = contextDir(flag);
  if (!existsSync(join(dir, 'workspace.yml'))) throw new Error(`no workspace.yml in ${dir}`);
  const core = openCore(dir);
  ensureFresh(core);
  return core;
}

const print = (value: unknown) => console.log(JSON.stringify(value, null, 2));

/** Runs one query against an up to date index and prints its JSON. */
function query(flag: string | undefined, answer: (core: Core) => unknown): void {
  print(answer(freshCore(flag)));
}

async function graphIndex(flag: string | undefined, repos: string[]): Promise<void> {
  const core = freshCore(flag);
  const result = await indexGraph(core, await cbmExec(process.env), repos);
  print(result);
  if (result.failed.length) process.exitCode = 1;
}

async function graphStatus(flag: string | undefined): Promise<void> {
  const core = freshCore(flag);
  let version: string | null = null;
  let error: string | undefined;
  try {
    await cbmExec(process.env);
    version = CBM_VERSION;
  } catch (e) {
    error = (e as Error).message;
  }
  print({
    version,
    ...(error && { error }),
    graph_indexed_at: getMeta(core.db, 'graph_indexed_at') ?? null,
    links: core.db.prepare('SELECT COUNT(*) AS n FROM graph_links').get()!.n,
  });
}

async function exportLegacy(out: string, container: string, input: string | undefined, force: boolean): Promise<void> {
  const dump = input ? parseDump(readFileSync(input, 'utf8')) : await readDump(container);
  const { files, counts } = exportDump(dump);
  const leftover = writeExport(out, files, force);
  // Kept: some may be written by hand. The rest describe what is gone and should be removed by a person.
  print({ ...counts, ...(leftover.length && { leftover }) });
}

/** Run by the session start hook, so it never fails and says nothing when something is wrong. */
function hint(): void {
  try {
    const text = sessionHint({ cwd: process.cwd(), env: process.env });
    if (text) console.log(text);
  } catch {
    // nothing to say
  }
}

async function main(): Promise<void> {
  if (process.argv[2] === 'hint') return hint();
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      context: { type: 'string' }, force: { type: 'boolean' }, direction: { type: 'string' },
      out: { type: 'string' }, container: { type: 'string' }, input: { type: 'string' }, args: { type: 'string' }, cwd: { type: 'string' },
    },
  });
  const [command, ...args] = positionals;
  const { context } = values;
  if (command === 'init' && args.length === 1) init(args[0], values.force ?? false);
  else if (command === 'check' && args.length === 0) check(contextDir(context));
  else if (command === 'reindex' && args.length === 0) query(context, reindex);
  else if (command === 'apps' && args.length === 0) query(context, listApps);
  else if (command === 'app' && args.length === 1) query(context, core => getApp(core, args[0]));
  else if (command === 'links' && args.length === 1) {
    const direction = values.direction ?? 'both';
    if (direction !== 'in' && direction !== 'out' && direction !== 'both') {
      throw new Error('--direction must be one of in, out, both');
    }
    query(context, core => appLinks(core, args[0], direction));
  } else if (command === 'search' && args.length > 0) query(context, core => search(core, args.join(' ')));
  else if (command === 'graph' && args[0] === 'index') await graphIndex(context, args.slice(1));
  else if (command === 'graph' && args[0] === 'status' && args.length === 1) await graphStatus(context);
  else if (command === 'mcp' && args.length === 0) await serveMcp(process.env);
  else if (command === 'tool' && args.length === 1) {
    print(runTool(args[0], JSON.parse(values.args ?? '{}'), { cwd: resolve(values.cwd ?? '.'), env: process.env }));
  }
  else if (command === 'export-legacy' && args.length === 0 && values.out) {
    await exportLegacy(values.out, values.container ?? 'constellation-db-1', values.input, values.force ?? false);
  }
  else {
    console.error(USAGE);
    process.exitCode = 1;
  }
}

try {
  await main();
} catch (e) {
  console.error((e as Error).message);
  process.exitCode = 1;
}
