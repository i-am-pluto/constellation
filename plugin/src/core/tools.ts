import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { isAbsolute, join, relative, sep } from 'node:path';
import { appFor } from '../graph/cbm.ts';
import { loadContext } from './files.ts';
import { dbPath, repoPath, resolveContextDir } from './paths.ts';
import { appLinks, ensureFresh, getApp, listApps, openCore, search, type Core } from './query.ts';
import { parseWorkspace, type Workspace } from './schema.ts';
import { TOOLS } from './tool-specs.ts';

interface Where { cwd: string; env: NodeJS.ProcessEnv }

/** A locked index fails a tool call quickly instead of holding up the host. */
const BUSY_TIMEOUT_MS = 1000;

function answer(core: Core, name: string, args: Record<string, string>): unknown {
  if (name === 'list_apps') return listApps(core);
  if (name === 'get_app') return getApp(core, args.app);
  if (name === 'search_context') return search(core, args.query);
  const direction = args.direction ?? 'both';
  if (direction !== 'in' && direction !== 'out' && direction !== 'both') {
    throw new Error('direction must be one of in, out, both');
  }
  return appLinks(core, args.app, direction);
}

export function runTool(name: string, args: Record<string, string>, { cwd, env }: Where): unknown {
  const spec = TOOLS.find(t => t.name === name);
  if (!spec) throw new Error(`unknown tool ${name}`);
  for (const [param, { required }] of Object.entries(spec.params)) {
    const value: unknown = args[param];
    if (value === undefined ? required : typeof value !== 'string') {
      throw new Error(`${name} needs the string argument "${param}"`);
    }
  }
  const dir = resolveContextDir({ cwd, env });
  if (!dir) return { error: 'No context repo. Run: cstl init <dir>' };
  if (!existsSync(join(dir, 'workspace.yml'))) return { error: `No workspace.yml in ${dir}. Run: cstl init <dir>` };
  let core: Core | undefined;
  try {
    core = openCore(dir, env, BUSY_TIMEOUT_MS);
    ensureFresh(core);
    return answer(core, name, args);
  } catch (e) {
    // SQLite's own messages ("file is not a database") do not say which file.
    if ((e as NodeJS.ErrnoException).code !== 'ERR_SQLITE_ERROR') throw e;
    throw new Error(`index ${dbPath(dir, env)}: ${(e as Error).message}`);
  } finally {
    core?.db.close();
  }
}

function real(path: string): string | null {
  try {
    return realpathSync(path);
  } catch {
    return null;
  }
}

/** `path` relative to `dir` when it is `dir` or inside it (by whole segments), else null. */
function within(dir: string, path: string): string | null {
  const rel = relative(dir, path);
  return rel === '..' || rel.startsWith(`..${sep}`) || isAbsolute(rel) ? null : rel;
}

/**
 * What a new session is told, or '' when it is not inside the context repo or a known code repo. Reads only the
 * files, never the index, so it cannot wait on a lock or create a database.
 */
export function sessionHint({ cwd, env }: Where): string {
  const dir = resolveContextDir({ cwd, env });
  const here = real(cwd);
  if (!dir || !here) return '';
  let repos: Workspace['repos'] = {};
  try {
    repos = parseWorkspace(readFileSync(join(dir, 'workspace.yml'), 'utf8')).repos;
  } catch {
    if (!existsSync(join(dir, 'workspace.yml'))) return '';
  }

  // The deepest repo holding cwd wins.
  let repo: { key: string; file: string } | undefined;
  for (const [key, { path }] of Object.entries(repos)) {
    if (!path) continue;
    const root = real(repoPath(dir, path, env));
    const file = root === null ? null : within(root, here);
    if (file !== null && (!repo || file.length < repo.file.length)) repo = { key, file };
  }
  const context = real(dir);
  if (!repo && (context === null || within(context, here) === null)) return '';

  const { apps } = loadContext(dir);
  if (apps.length === 0) return '';
  const names = apps.slice(0, 20).map(a => a.name).join(', ');
  let hint = `Constellation knows ${apps.length} apps (${names}). For who-calls-what, owners and logs use its tools.`;
  if (repo) {
    const app = appFor(apps, repo.key, repo.file.split(sep).join('/'));
    if (apps.some(a => a.name === app)) hint += ` This directory is ${app}.`;
  }
  return hint;
}
