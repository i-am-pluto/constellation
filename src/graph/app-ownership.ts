/** Which app a file in a repo belongs to. */
import { posix } from 'node:path';
import type { App } from '../context/model.ts';

/** A clean repo-relative directory; '' is the repo root. */
const cleanDir = (path: string): string => posix.normalize(`${path}/`).replace(/^(\.\/|\/)+|\/+$/g, '');

const isUnder = (file: string, dir: string): boolean => dir === '' || file === dir || file.startsWith(`${dir}/`);

/**
 * The app with the deepest `path` holding the file, else the repo's only app, else the repo key itself.
 */
export function appOwningFile(apps: App[], repo: string, file: string | undefined): string {
  const inRepo = apps.filter(app => app.repo === repo);
  let best: string | undefined;
  let bestLength = -1;
  for (const app of inRepo) {
    if (app.path === undefined || file === undefined) continue;
    const dir = cleanDir(app.path);
    if (dir.length > bestLength && isUnder(file, dir)) {
      best = app.name;
      bestLength = dir.length;
    }
  }
  return best ?? (inRepo.length === 1 ? inRepo[0].name : repo);
}
