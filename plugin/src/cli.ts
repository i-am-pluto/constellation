import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { loadContext } from './core/files.ts';
import { configPath, resolveContextDir } from './core/paths.ts';

const USAGE = `usage: cstl <command> [--context <dir>]
  init <dir> [--force]   create a context repo and point this user at it
  check                  report files that cannot be read`;

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { context: { type: 'string' }, force: { type: 'boolean' } },
});
const [command, ...args] = positionals;

function init(target: string): void {
  const dir = resolve(target);
  const file = configPath(process.env);
  let config: Record<string, unknown> = {};
  try {
    config = JSON.parse(readFileSync(file, 'utf8'));
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code !== 'ENOENT' && !values.force) {
      throw new Error(`cannot read ${file}; fix it or pass --force`);
    }
  }
  const current = config?.context;
  if (current && resolve(dirname(file), String(current)) !== dir && !values.force) {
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

function contextDir(): string {
  const dir = resolveContextDir({ flag: values.context, cwd: process.cwd(), env: process.env });
  if (!dir) throw new Error('No context repo. Run: cstl init <dir>');
  return dir;
}

function check(): void {
  const { problems } = loadContext(contextDir());
  for (const p of problems) console.log(`${p.file}: ${p.message}`);
  if (problems.length) process.exitCode = 1;
}

try {
  if (command === 'init' && args.length === 1) init(args[0]);
  else if (command === 'check' && args.length === 0) check();
  else {
    console.error(USAGE);
    process.exitCode = 1;
  }
} catch (e) {
  console.error((e as Error).message);
  process.exitCode = 1;
}
