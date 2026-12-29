/** workspace.yml as it is now, and where its code repos are on this machine. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { WORKSPACE_FILE } from '../constants.ts';
import { resolveRepoPath } from './locations.ts';
import type { Workspace } from './model.ts';
import { parseWorkspace } from './parse-workspace.ts';

/** Null when workspace.yml cannot be read: `cstl check` says why. */
export function tryReadWorkspace(contextDir: string): Workspace | null {
  try {
    return parseWorkspace(readFileSync(join(contextDir, WORKSPACE_FILE), 'utf8'));
  } catch {
    return null;
  }
}

/** Repo key to absolute directory. */
export function readRepoDirs(contextDir: string, env: NodeJS.ProcessEnv): Map<string, string> {
  const repos = tryReadWorkspace(contextDir)?.repos ?? {};
  return new Map(Object.entries(repos).flatMap(([key, { path }]) =>
    path ? [[key, resolveRepoPath(contextDir, path, env)]] : []));
}
