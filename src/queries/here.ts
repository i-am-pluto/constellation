/** Which app a directory belongs to. */
import { realpathSync } from 'node:fs';
import { isAbsolute, relative, sep } from 'node:path';
import type { App } from '../context/model.ts';
import { readRepoDirs } from '../context/repos.ts';
import { appOwningFile } from '../graph/app-ownership.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { indexNotes } from './index-notes.ts';

export interface Here { app: string | null; repo: string | null; notes: string[] }
/** `path` is relative to the repo root. */
interface Location { repo: string; path: string }

function realPath(path: string): string | null {
  try {
    return realpathSync(path);
  } catch {
    return null;
  }
}

/** `path` relative to `dir` when it is `dir` or inside it (by whole segments), else null. */
function relativeInside(dir: string, path: string): string | null {
  const rel = relative(dir, path);
  return rel === '..' || rel.startsWith(`..${sep}`) || isAbsolute(rel) ? null : rel;
}

/** The deepest repo holding the directory. */
function locate(directory: string, repoDirs: Map<string, string>): Location | undefined {
  const here = realPath(directory);
  let deepest: Location | undefined;
  for (const [repo, dir] of repoDirs) {
    const root = realPath(dir);
    const path = here === null || root === null ? null : relativeInside(root, here);
    if (path !== null && (!deepest || path.length < deepest.path.length)) deepest = { repo, path };
  }
  return deepest;
}

export function findHere(index: ContextIndex, directory: string, env: NodeJS.ProcessEnv): Here {
  return readSnapshot(index.db, () => {
    const location = locate(directory, readRepoDirs(index.contextDir, env));
    const apps = index.db.prepare('SELECT data FROM apps').all().map(row => JSON.parse(row.data as string) as App);
    const owner = location && appOwningFile(apps, location.repo, location.path.split(sep).join('/'));
    const app = apps.some(candidate => candidate.name === owner) ? owner! : null;
    return { app, repo: location?.repo ?? null, notes: indexNotes(index) };
  });
}
