/** Reads a whole context repo. A file that cannot be read or parsed becomes a problem; the rest still load. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { APPS_DIR, DECISIONS_DIR, TASKS_DIR, WORKSPACE_FILE } from '../constants.ts';
import { errorCode, errorMessage, NOT_FOUND } from '../shared/errors.ts';
import { listContextMarkdown } from './files.ts';
import type { App, Note, NoteKind, Problem, Workspace } from './model.ts';
import { noteTitle } from './note-title.ts';
import { parseApp } from './parse-app.ts';
import { parseWorkspace } from './parse-workspace.ts';
import { connectionRoles } from './roles.ts';
import { boardStatuses } from './statuses.ts';
import { parseTaskFile } from './task.ts';
import { splitFrontmatter } from './yaml.ts';

const NOTE_DIRS: [subdir: string, kind: NoteKind][] = [[DECISIONS_DIR, 'decision'], [TASKS_DIR, 'task']];

export type LoadedApp = App & { file: string };
export interface Context { workspace: Workspace; apps: LoadedApp[]; notes: Note[]; problems: Problem[] }
type ReadFile = <T>(file: string, parse: (text: string) => T) => T | undefined;

function parseNote(file: string, kind: NoteKind, text: string): Note {
  if (kind === 'task') {
    const { title, body } = parseTaskFile(file, text).task;
    return { kind, file, title, body };
  }
  const { data, body } = splitFrontmatter(text);
  return { kind, file, title: noteTitle(file, data, body), body };
}

function loadApps(contextDir: string, read: ReadFile): LoadedApp[] {
  return listContextMarkdown(contextDir, APPS_DIR).flatMap(file => {
    const app = read(file, text => parseApp(file, text));
    return app ? [{ ...app, file }] : [];
  });
}

function loadNotes(contextDir: string, read: ReadFile, columns: string[] | undefined, problems: Problem[]): Note[] {
  return NOTE_DIRS.flatMap(([subdir, kind]) => listContextMarkdown(contextDir, subdir).flatMap(file => {
    const note = read(file, text => {
      const status = kind === 'task' ? parseTaskFile(file, text).task.status : undefined;
      // Reported but still searchable: the column may have been removed by someone else.
      if (columns && status && !columns.includes(status)) {
        problems.push({ file, message: `status: must be one of ${columns.join(', ')}` });
      }
      return parseNote(file, kind, text);
    });
    return note ? [note] : [];
  }));
}

/** Reported but still loaded: the role may have been removed by someone else. */
function findUnknownRoles(apps: LoadedApp[], workspace: Workspace): Problem[] {
  const known = new Set(connectionRoles(workspace).map(role => role.name));
  return apps.flatMap(({ file, connections }) => connections.flatMap(({ role }, i) => known.has(role) ? [] : [{
    file, message: `connections[${i}].role: not a role; see cstl roles, or add it with cstl role add`,
  }]));
}

export function loadContext(contextDir: string): Context {
  const problems: Problem[] = [];
  const read: ReadFile = (file, parse) => {
    try {
      return parse(readFileSync(join(contextDir, file), 'utf8'));
    } catch (e) {
      problems.push({ file, message: errorCode(e) === NOT_FOUND ? 'not found' : errorMessage(e) });
    }
  };
  const parsed = read(WORKSPACE_FILE, parseWorkspace);
  const workspace = parsed ?? { repos: {}, connectors: {}, parties: {} };
  // Unknown when workspace.yml is broken.
  const columns = parsed && boardStatuses(parsed).map(status => status.name);
  const apps = loadApps(contextDir, read);
  const notes = loadNotes(contextDir, read, columns, problems);
  if (parsed) problems.push(...findUnknownRoles(apps, parsed));
  return { workspace, apps, notes, problems };
}
