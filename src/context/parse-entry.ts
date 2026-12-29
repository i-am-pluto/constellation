/** The `skills`, `agents` and `plugins` lists, wherever they appear. */
import { KINDS, NAME_PATTERN, type Kind } from '../constants.ts';
import { fail, readList, readMap, readString, type Raw } from './fields.ts';
import type { Attachments, Entry } from './model.ts';

/** `skill` is listed under `skills`, and so on. */
export const listKey = <K extends Kind>(kind: K) => `${kind}s` as const;

function parseEntry(kind: Kind, value: unknown, field: string): Entry {
  const raw = readMap(value, field);
  const name = readString(raw[kind], `${field}.${kind}`);
  // It becomes a path segment in the context repo and in a harness.
  if (!NAME_PATTERN.test(name)) fail(`${field}.${kind}`, `must match ${NAME_PATTERN.source}`);
  return { do: readString(raw.do, `${field}.do`), [kind]: name, when: readString(raw.when, `${field}.when`) };
}

export function readAttachments(raw: Raw, field: string): Attachments {
  const lists: Attachments = { skills: [] };
  for (const kind of KINDS) {
    const key = listKey(kind);
    const entries = readList(raw[key], `${field}.${key}`, (value, at) => parseEntry(kind, value, at));
    if (entries.length) lists[key] = entries;
  }
  return lists;
}
