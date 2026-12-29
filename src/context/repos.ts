/** Where the code repos listed in workspace.yml are on this machine. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { WORKSPACE_FILE } from '../constants.ts';
import { resolveRepoPath } from './locations.ts';
import { parseWorkspace } from './parse-workspace.ts';

/** Repo key to absolute directory. Empty when workspace.yml cannot be read: `cstl check` says why. */
export function readRepoDirs(contextDir: string, env: NodeJS.ProcessEnv): Map<string, string> {
  try {
    const { repos } = parseWorkspace(readFileSync(join(contextDir, WORKSPACE_FILE), 'utf8'));
    return new Map(Object.entries(repos).flatMap(([key, { path }]) =>
      path ? [[key, resolveRepoPath(contextDir, path, env)]] : []));
  } catch {
    return new Map();
  }
}
