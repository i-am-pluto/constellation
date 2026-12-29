/** Where the user config, the context repo, its code repos and its index live on disk. */
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { CLI_NAME, ENV, WORKSPACE_FILE } from '../constants.ts';
import { sha256Hex } from '../shared/hash.ts';

const CONFIG_FILE = 'config.json';
const DB_HASH_LENGTH = 12;

const homeDir = (env: NodeJS.ProcessEnv): string => env[ENV.home] || homedir();

export const hasWorkspaceFile = (dir: string): boolean => existsSync(join(dir, WORKSPACE_FILE));

export const userConfigPath = (env: NodeJS.ProcessEnv): string =>
  join(env[ENV.configHome] || join(homeDir(env), '.config'), CLI_NAME, CONFIG_FILE);

/** The context pointer in the user config, or null when there is none or the file is unreadable. */
function readConfiguredContext(env: NodeJS.ProcessEnv): string | null {
  const file = userConfigPath(env);
  try {
    const { context } = JSON.parse(readFileSync(file, 'utf8'));
    return typeof context === 'string' && context ? resolve(dirname(file), context) : null;
  } catch {
    return null;
  }
}

/** In order: `--context`, `CSTL_CONTEXT`, a `workspace.yml` at or above `cwd`, the user config. */
export function resolveContextDir(opts: { flag?: string; cwd: string; env: NodeJS.ProcessEnv }): string | null {
  const explicit = opts.flag || opts.env[ENV.context];
  if (explicit) return resolve(opts.cwd, explicit);
  for (let dir = resolve(opts.cwd); ; dir = dirname(dir)) {
    if (hasWorkspaceFile(dir)) return dir;
    if (dir === dirname(dir)) return readConfiguredContext(opts.env);
  }
}

/** A repo path from workspace.yml: `~` is the home directory, anything relative is under the context repo. */
export function resolveRepoPath(contextDir: string, path: string, env: NodeJS.ProcessEnv): string {
  const isInHome = path === '~' || path.startsWith('~/');
  return resolve(contextDir, isInHome ? homeDir(env) + path.slice(1) : path);
}

export function databasePath(contextDir: string, env: NodeJS.ProcessEnv): string {
  const override = env[ENV.database];
  if (override) return override;
  const hash = sha256Hex(realpathSync(contextDir)).slice(0, DB_HASH_LENGTH);
  const dataHome = env[ENV.dataHome] || join(homeDir(env), '.local', 'share');
  return join(dataHome, CLI_NAME, `${hash}.db`);
}
