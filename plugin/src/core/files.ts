import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { parseApp, parseWorkspace, splitFrontmatter, type App, type Problem, type Workspace } from './schema.ts';

export interface Note { kind: 'decision' | 'task'; file: string; title: string; body: string }

const WORKSPACE = 'workspace.yml';
const NOTE_DIRS = [['decisions', 'decision'], ['tasks', 'task']] as const;

/** Relative paths of the markdown files in one context subdirectory, sorted. A missing directory is empty. */
function markdown(dir: string, sub: string): string[] {
  try {
    return readdirSync(join(dir, sub)).filter(f => f.endsWith('.md') && !f.startsWith('.')).sort()
      .map(f => `${sub}/${f}`);
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === 'ENOENT') return [];
    throw e;
  }
}

/** `relpath:mtimeMs:size` of every file `loadContext` reads. */
export function contextStats(dir: string): string[] {
  const files = [WORKSPACE, ...['apps', ...NOTE_DIRS.map(d => d[0])].flatMap(sub => markdown(dir, sub))];
  return files.flatMap(file => {
    const stat = statSync(join(dir, file), { throwIfNoEntry: false });
    return stat ? [`${file}:${stat.mtimeMs}:${stat.size}`] : [];
  }).sort();
}

function noteTitle(file: string, data: unknown, body: string): string {
  const title = (data as { title?: unknown } | null | undefined)?.title;
  if (typeof title === 'string' && title) return title;
  return /^#[ \t]+(.+?)[ \t]*$/m.exec(body)?.[1] ?? file.slice(file.indexOf('/') + 1, -'.md'.length);
}

/** Reads a context repo. A file that cannot be read or parsed becomes a problem; the rest still load. */
export function loadContext(dir: string): {
  workspace: Workspace; apps: (App & { file: string })[]; notes: Note[]; problems: Problem[];
} {
  const problems: Problem[] = [];
  const attempt = <T>(file: string, read: (text: string) => T): T | undefined => {
    try {
      return read(readFileSync(join(dir, file), 'utf8'));
    } catch (e) {
      const missing = (e as NodeJS.ErrnoException).code === 'ENOENT';
      problems.push({ file, message: missing ? 'not found' : (e as Error).message });
    }
  };

  const workspace = attempt(WORKSPACE, parseWorkspace) ?? { repos: {}, connectors: {}, parties: {} };
  const apps = markdown(dir, 'apps').flatMap(file => {
    const app = attempt(file, text => parseApp(file, text));
    return app ? [{ ...app, file }] : [];
  });
  const notes = NOTE_DIRS.flatMap(([sub, kind]) => markdown(dir, sub).flatMap(file => {
    const note = attempt(file, text => {
      const { data, body } = splitFrontmatter(text);
      return { kind, file, title: noteTitle(file, data, body), body };
    });
    return note ? [note] : [];
  }));
  return { workspace, apps, notes, problems };
}
