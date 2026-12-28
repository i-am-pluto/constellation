import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { loadContext } from './core/files.ts';
import { configPath, resolveContextDir } from './core/paths.ts';
import { appLinks, ensureFresh, getApp, listApps, openCore, reindex, search, type Core } from './core/query.ts';

const USAGE = `usage: cstl <command> [--context <dir>]
  init <dir> [--force]   create a context repo and point this user at it
  check                  report files that cannot be read
  reindex                rebuild the search index
  apps                   list apps
  app <name>             one app
  links <name> [--direction in|out|both]
  search <query>         search apps, decisions and tasks`;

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

/** Runs one query against an up to date index and prints its JSON. */
function query(flag: string | undefined, answer: (core: Core) => unknown): void {
  const dir = contextDir(flag);
  if (!existsSync(join(dir, 'workspace.yml'))) throw new Error(`no workspace.yml in ${dir}`);
  const core = openCore(dir);
  ensureFresh(core);
  console.log(JSON.stringify(answer(core), null, 2));
}

function main(): void {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: { context: { type: 'string' }, force: { type: 'boolean' }, direction: { type: 'string' } },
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
  else {
    console.error(USAGE);
    process.exitCode = 1;
  }
}

try {
  main();
} catch (e) {
  console.error((e as Error).message);
  process.exitCode = 1;
}
