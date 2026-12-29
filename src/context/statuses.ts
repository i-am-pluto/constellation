/** The board's columns, as `statuses` in workspace.yml: a name, or `{ name, closed: true }`. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { parseDocument } from 'yaml';
import { ALL_STATUSES_FILTER, DEFAULT_STATUSES, WORKSPACE_FILE } from '../constants.ts';
import { errorMessage } from '../shared/errors.ts';
import { writeFileAtomically } from '../shared/write-file.ts';
import { fail, isAbsent, readList, readMap, readString } from './fields.ts';
import type { BoardStatus, Workspace } from './model.ts';
import { parseWorkspace } from './parse-workspace.ts';

const STATUS_NAME = /^[a-z0-9][a-z0-9_-]*$/;

export function assertStatusName(name: string, field: string): void {
  if (!STATUS_NAME.test(name) || name === ALL_STATUSES_FILTER) {
    fail(field, `must match ^[a-z0-9][a-z0-9_-]*$ and not be "${ALL_STATUSES_FILTER}"`);
  }
}

function parseStatus(value: unknown, field: string): BoardStatus {
  const raw = typeof value === 'string' ? { name: value } : readMap(value, field);
  const name = readString(raw.name, `${field}.name`);
  assertStatusName(name, `${field}.name`);
  if (!isAbsent(raw.closed) && typeof raw.closed !== 'boolean') fail(`${field}.closed`, 'must be true or false');
  return { name, closed: raw.closed === true };
}

/** Undefined when the workspace does not define a board. */
export function parseStatuses(value: unknown): BoardStatus[] | undefined {
  if (isAbsent(value)) return undefined;
  const statuses = readList(value, 'statuses', parseStatus);
  if (statuses.length === 0) fail('statuses', 'needs at least one status');
  if (new Set(statuses.map(s => s.name)).size !== statuses.length) fail('statuses', 'must not repeat a name');
  return statuses;
}

export const boardStatuses = (workspace: Workspace): BoardStatus[] =>
  workspace.statuses ?? DEFAULT_STATUSES.map(status => ({ ...status }));

/** Unlike `loadContext`, fails on a broken workspace.yml: guessing the columns could misfile tasks. */
export function readStatuses(contextDir: string): BoardStatus[] {
  try {
    return boardStatuses(parseWorkspace(readFileSync(join(contextDir, WORKSPACE_FILE), 'utf8')));
  } catch (e) {
    throw new Error(`${WORKSPACE_FILE}: ${errorMessage(e)}`);
  }
}

/** Replaces only `statuses`, keeping the rest of the file and its comments. */
export function writeStatuses(contextDir: string, statuses: BoardStatus[]): void {
  const file = join(contextDir, WORKSPACE_FILE);
  const document = parseDocument(readFileSync(file, 'utf8'));
  document.set('statuses', document.createNode(statuses.map(s => s.closed ? s : s.name)));
  writeFileAtomically(file, document.toString({ lineWidth: 0 }));
}
