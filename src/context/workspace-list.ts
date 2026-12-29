/** A list in workspace.yml that the user owns: entries are a name, or a map with a name and more. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { parseDocument } from 'yaml';
import { WORKSPACE_FILE } from '../constants.ts';
import { errorMessage } from '../shared/errors.ts';
import { writeFileAtomically } from '../shared/write-file.ts';
import { fail, isAbsent, readList, readMap, readString, type Raw } from './fields.ts';
import type { Workspace } from './model.ts';
import { parseWorkspace } from './parse-workspace.ts';

const ENTRY_NAME = /^[a-z0-9][a-z0-9_-]*$/;

export function assertEntryName(name: string, field: string): void {
  if (!ENTRY_NAME.test(name)) fail(field, 'must match ^[a-z0-9][a-z0-9_-]*$');
}

/** Undefined when the workspace does not define the list. */
export function parseEntries<T extends { name: string }>(
  value: unknown, section: string, readEntry: (raw: Raw, name: string, field: string) => T,
): T[] | undefined {
  if (isAbsent(value)) return undefined;
  const entries = readList(value, section, (item, field) => {
    const raw = typeof item === 'string' ? { name: item } : readMap(item, field);
    return readEntry(raw, readString(raw.name, `${field}.name`), field);
  });
  if (new Set(entries.map(entry => entry.name)).size !== entries.length) fail(section, 'must not repeat a name');
  return entries;
}

/** Unlike `loadContext`, fails on a broken workspace.yml: guessing its lists could misfile what is written. */
export function readWorkspace(contextDir: string): Workspace {
  try {
    return parseWorkspace(readFileSync(join(contextDir, WORKSPACE_FILE), 'utf8'));
  } catch (e) {
    throw new Error(`${WORKSPACE_FILE}: ${errorMessage(e)}`);
  }
}

/** Replaces only `section`, keeping the rest of the file and its comments. */
export function writeWorkspaceList(contextDir: string, section: string, items: unknown[]): void {
  const file = join(contextDir, WORKSPACE_FILE);
  const document = parseDocument(readFileSync(file, 'utf8'));
  document.set(section, document.createNode(items));
  writeFileAtomically(file, document.toString({ lineWidth: 0 }));
}
