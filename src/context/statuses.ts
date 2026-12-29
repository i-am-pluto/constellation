/** The board's columns, as `statuses` in workspace.yml: a name, or `{ name, closed: true }`. */
import { ALL_STATUSES_FILTER, DEFAULT_STATUSES } from '../constants.ts';
import { fail, isAbsent } from './fields.ts';
import type { BoardStatus, Workspace } from './model.ts';
import { assertEntryName, parseEntries, readWorkspace, writeWorkspaceList } from './workspace-list.ts';

const SECTION = 'statuses';

export function assertStatusName(name: string, field: string): void {
  assertEntryName(name, field);
  // Reserved: `tasks --status all` means every column.
  if (name === ALL_STATUSES_FILTER) fail(field, `must match the rule for names and not be "${ALL_STATUSES_FILTER}"`);
}

/** Undefined when the workspace does not define a board. */
export function parseStatuses(value: unknown): BoardStatus[] | undefined {
  const statuses = parseEntries(value, SECTION, (raw, name, field) => {
    assertStatusName(name, `${field}.name`);
    if (!isAbsent(raw.closed) && typeof raw.closed !== 'boolean') fail(`${field}.closed`, 'must be true or false');
    return { name, closed: raw.closed === true };
  });
  if (statuses?.length === 0) fail(SECTION, 'needs at least one status');
  return statuses;
}

export const boardStatuses = (workspace: Workspace): BoardStatus[] =>
  workspace.statuses ?? DEFAULT_STATUSES.map(status => ({ ...status }));

export const readStatuses = (contextDir: string): BoardStatus[] => boardStatuses(readWorkspace(contextDir));

export const writeStatuses = (contextDir: string, statuses: BoardStatus[]): void =>
  writeWorkspaceList(contextDir, SECTION, statuses.map(s => s.closed ? s : s.name));
