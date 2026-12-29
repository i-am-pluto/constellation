/**
 * The task board: the files in `tasks/`, so git shares it. Writes run inside an index transaction, so two
 * processes on one machine cannot claim the same task or take the same id.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { basename, join } from 'node:path';
import {
  ALL_STATUSES_FILTER, CLI_NAME, MARKDOWN_EXT, TASKS_DIR,
} from '../constants.ts';
import { listContextMarkdown } from '../context/files.ts';
import type { BoardStatus } from '../context/model.ts';
import { readStatuses } from '../context/statuses.ts';
import { parseTaskFile, renderTaskFile, type Task, type TaskFile } from '../context/task.ts';
import { loadAppNames, type AppNames } from '../queries/app-names.ts';
import { errorMessage } from '../shared/errors.ts';
import { writeFileAtomically } from '../shared/write-file.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { transaction } from '../store/database.ts';

const NUMBERED_ID = /^T-(\d+)$/;

/** A task as the board shows it: always in a column. */
export type BoardTask = Task & { status: string };
export type TaskSummary = Omit<BoardTask, 'body'>;

const taskFile = (id: string): string => `${TASKS_DIR}/${id}${MARKDOWN_EXT}`;

export const taskIds = (contextDir: string): string[] =>
  listContextMarkdown(contextDir, TASKS_DIR).map(file => basename(file, MARKDOWN_EXT));

export function readTask(contextDir: string, id: string): TaskFile {
  const file = taskFile(id);
  return parseTaskFile(file, readFileSync(join(contextDir, file), 'utf8'));
}

/** The id is matched against the files there are, so it can never reach outside `tasks/`. */
function requireTask(contextDir: string, id: string): TaskFile {
  if (!taskIds(contextDir).includes(id)) throw new Error(`no task "${id}". Run: ${CLI_NAME} tasks`);
  try {
    return readTask(contextDir, id);
  } catch (e) {
    throw new Error(`${taskFile(id)}: ${errorMessage(e)}`);
  }
}

export function writeTask(contextDir: string, id: string, frontmatter: TaskFile['frontmatter'], body: string): void {
  writeFileAtomically(join(contextDir, taskFile(id)), renderTaskFile(frontmatter, body));
}

export function requireStatus(statuses: BoardStatus[], name: string): BoardStatus {
  const status = statuses.find(candidate => candidate.name === name);
  if (!status) throw new Error(`status must be one of ${statuses.map(s => s.name).join(', ')}`);
  return status;
}

const placeOnBoard = (task: Task, statuses: BoardStatus[]): BoardTask =>
  ({ ...task, status: task.status ?? statuses[0].name });

function requireApp(names: AppNames, name: string): string {
  const slug = names.resolve(name);
  if (slug) return slug;
  const suggestions = names.suggest(name);
  throw new Error(`no app "${name}"${suggestions.length ? `. Did you mean: ${suggestions.join(', ')}` : ''}`);
}

const nextId = (contextDir: string): string => {
  const numbers = taskIds(contextDir).map(id => Number(NUMBERED_ID.exec(id)?.[1] ?? 0));
  return `T-${numbers.reduce((highest, n) => Math.max(highest, n), 0) + 1}`;
};

const summarize = ({ body: _, ...summary }: BoardTask): TaskSummary => summary;

/** Open tasks by default; `status` picks one column, or all of them. */
export function listTasks(
  index: ContextIndex, filter: { status?: string; app?: string },
): { statuses: string[]; tasks: TaskSummary[]; notes: string[] } {
  const statuses = readStatuses(index.contextDir);
  const columns = statuses.map(status => status.name);
  const wanted = filter.status === undefined || filter.status === ALL_STATUSES_FILTER
    ? undefined : filter.status;
  const closed = new Set(statuses.filter(status => status.closed).map(status => status.name));
  const names = loadAppNames(index);
  const app = filter.app === undefined ? undefined : requireApp(names, filter.app);

  let unreadable = 0;
  const all = taskIds(index.contextDir).flatMap(id => {
    try {
      return [summarize(placeOnBoard(readTask(index.contextDir, id).task, statuses))];
    } catch {
      unreadable++;
      return [];
    }
  });
  const stray = all.filter(task => !columns.includes(task.status));
  // A status that is no column is only accepted while a task still has it.
  if (wanted !== undefined && !stray.some(task => task.status === wanted)) requireStatus(statuses, wanted);

  const inColumn = ({ status }: TaskSummary) =>
    wanted !== undefined ? status === wanted : filter.status === ALL_STATUSES_FILTER || !closed.has(status);
  const isAboutApp = (task: TaskSummary) =>
    app === undefined || task.apps.some(name => names.resolve(name) === app);
  /** Stray statuses go after the last column. */
  const position = ({ status }: TaskSummary) => columns.includes(status) ? columns.indexOf(status) : columns.length;
  const tasks = all.filter(task => inColumn(task) && isAboutApp(task))
    .sort((a, b) => position(a) - position(b) || a.id.localeCompare(b.id, 'en', { numeric: true }));

  const notes: string[] = [];
  if (unreadable) notes.push(`${unreadable} task files have errors; run ${CLI_NAME} check`);
  if (stray.length) {
    notes.push(`not in any column, move them: ${stray.map(task => `${task.id} (${task.status})`).join(', ')}`);
  }
  return { statuses: columns, tasks, notes };
}

export function showTask(index: ContextIndex, id: string): { task: BoardTask } {
  const { task } = requireTask(index.contextDir, id);
  return { task: placeOnBoard(task, readStatuses(index.contextDir)) };
}

export function addTask(
  index: ContextIndex, input: { title: string; apps: string[]; body?: string },
): { task: BoardTask } {
  const title = input.title.trim();
  if (!title) throw new Error('a task needs a title');
  return transaction(index.db, () => {
    const status = readStatuses(index.contextDir)[0].name;
    const names = loadAppNames(index);
    const apps = [...new Set(input.apps.map(name => requireApp(names, name)))];
    const id = nextId(index.contextDir);
    const body = input.body ? `${input.body}\n` : '';
    mkdirSync(join(index.contextDir, TASKS_DIR), { recursive: true });
    writeTask(index.contextDir, id, { title, status, apps }, body);
    return { task: { id, title, status, apps, body } };
  });
}

const appendNote = (body: string, note: string): string =>
  `${body}${body && !body.endsWith('\n') ? '\n' : ''}- ${note}\n`;

/** Fails when the task is already there, so moving to a working column claims it. */
export function moveTask(index: ContextIndex, id: string, status: string, note?: string): { task: BoardTask } {
  return transaction(index.db, () => {
    const statuses = readStatuses(index.contextDir);
    requireStatus(statuses, status);
    const { task, frontmatter } = requireTask(index.contextDir, id);
    if (placeOnBoard(task, statuses).status === status) throw new Error(`${id} is already ${status}`);
    const body = note ? appendNote(task.body, note) : task.body;
    writeTask(index.contextDir, id, { ...frontmatter, status }, body);
    return { task: { ...task, status, body } };
  });
}
