import { createHash } from 'node:crypto';
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';

const home = (env: NodeJS.ProcessEnv) => env.HOME || homedir();

export const configPath = (env: NodeJS.ProcessEnv): string =>
  join(env.XDG_CONFIG_HOME || join(home(env), '.config'), 'cstl', 'config.json');

/** The context pointer in the user config, or null when there is none or the file is unreadable. */
function configuredContext(env: NodeJS.ProcessEnv): string | null {
  const file = configPath(env);
  try {
    const { context } = JSON.parse(readFileSync(file, 'utf8'));
    return typeof context === 'string' && context ? resolve(dirname(file), context) : null;
  } catch {
    return null;
  }
}

export function resolveContextDir(opts: { flag?: string; cwd: string; env: NodeJS.ProcessEnv }): string | null {
  const explicit = opts.flag || opts.env.CSTL_CONTEXT;
  if (explicit) return resolve(opts.cwd, explicit);
  for (let dir = resolve(opts.cwd); ; dir = dirname(dir)) {
    if (existsSync(join(dir, 'workspace.yml'))) return dir;
    if (dir === dirname(dir)) return configuredContext(opts.env);
  }
}

/** A repo path from workspace.yml: `~` is the home directory, anything relative is under the context repo. */
export function repoPath(contextDir: string, path: string, env: NodeJS.ProcessEnv): string {
  return resolve(contextDir, path === '~' || path.startsWith('~/') ? home(env) + path.slice(1) : path);
}

export function dbPath(contextDir: string, env: NodeJS.ProcessEnv): string {
  if (env.CSTL_DB) return env.CSTL_DB;
  const hash = createHash('sha256').update(realpathSync(contextDir)).digest('hex').slice(0, 12);
  return join(env.XDG_DATA_HOME || join(home(env), '.local', 'share'), 'cstl', `${hash}.db`);
}
