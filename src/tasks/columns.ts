/** Changing the board itself. Tasks in a renamed or removed column move with the change. */
import type { BoardStatus } from '../context/model.ts';
import { assertStatusName, readStatuses, writeStatuses } from '../context/statuses.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { transaction } from '../store/database.ts';
import { readTask, requireStatus, taskIds, writeTask } from './board.ts';

export interface BoardChange { statuses: BoardStatus[]; moved?: string[] }

/** Reads the columns, lets `change` edit them and writes them back, one writer at a time. */
function editBoard(index: ContextIndex, change: (statuses: BoardStatus[]) => BoardChange): BoardChange {
  return transaction(index.db, () => {
    const result = change(readStatuses(index.contextDir));
    writeStatuses(index.contextDir, result.statuses);
    return result;
  });
}

/** Ids of the tasks in a column; one without a `status` is in the first. Unreadable files are left alone. */
function tasksIn(contextDir: string, statuses: BoardStatus[], column: string): string[] {
  return taskIds(contextDir).filter(id => {
    try {
      return (readTask(contextDir, id).task.status ?? statuses[0].name) === column;
    } catch {
      return false;
    }
  });
}

function setStatus(contextDir: string, ids: string[], status: string): void {
  for (const id of ids) {
    const { task, frontmatter } = readTask(contextDir, id);
    writeTask(contextDir, id, { ...frontmatter, status }, task.body);
  }
}

function assertNewName(statuses: BoardStatus[], name: string): void {
  assertStatusName(name, 'status name');
  if (statuses.some(status => status.name === name)) throw new Error(`status "${name}" already exists`);
}

/** At the end when `before` is not given. */
function insert(statuses: BoardStatus[], status: BoardStatus, before: string | undefined): BoardStatus[] {
  const at = before === undefined ? statuses.length : statuses.indexOf(requireStatus(statuses, before));
  return statuses.toSpliced(at, 0, status);
}

export const listStatuses = ({ contextDir }: ContextIndex): BoardChange => ({ statuses: readStatuses(contextDir) });

export function addStatus(index: ContextIndex, name: string, opts: { before?: string; closed: boolean }): BoardChange {
  return editBoard(index, statuses => {
    assertNewName(statuses, name);
    return { statuses: insert(statuses, { name, closed: opts.closed }, opts.before) };
  });
}

/** Moves a column and/or changes whether it is closed; what is left undefined stays. */
export function editStatus(index: ContextIndex, name: string, opts: { before?: string; closed?: boolean }): BoardChange {
  return editBoard(index, statuses => {
    const current = requireStatus(statuses, name);
    const edited = { name, closed: opts.closed ?? current.closed };
    if (opts.before === undefined) return { statuses: statuses.map(s => s === current ? edited : s) };
    if (opts.before === name) throw new Error('a status cannot go before itself');
    return { statuses: insert(statuses.filter(s => s !== current), edited, opts.before) };
  });
}

export function renameStatus(index: ContextIndex, from: string, to: string): BoardChange {
  return editBoard(index, statuses => {
    const current = requireStatus(statuses, from);
    assertNewName(statuses, to);
    const moved = tasksIn(index.contextDir, statuses, from);
    setStatus(index.contextDir, moved, to);
    return { statuses: statuses.map(s => s === current ? { ...s, name: to } : s), moved };
  });
}

/** A column that still has tasks needs `to`, the column they go to. */
export function removeStatus(index: ContextIndex, name: string, to?: string): BoardChange {
  return editBoard(index, statuses => {
    const current = requireStatus(statuses, name);
    const remaining = statuses.filter(s => s !== current);
    if (remaining.length === 0) throw new Error('the board needs at least one status');
    const moved = tasksIn(index.contextDir, statuses, name);
    if (to !== undefined) requireStatus(remaining, to);
    else if (moved.length) {
      throw new Error(`${moved.join(', ')} ${moved.length > 1 ? 'are' : 'is'} in ${name}; add --to <status>`);
    }
    if (to !== undefined) setStatus(index.contextDir, moved, to);
    return { statuses: remaining, moved };
  });
}

